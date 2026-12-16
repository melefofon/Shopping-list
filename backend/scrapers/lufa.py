from datetime import datetime, timedelta
import re
import time
from typing import Optional

import httpx
from bs4 import BeautifulSoup

from backend.config import STORE_LABELS, settings
from backend.intelligence import (
    classify_flyer_deal,
    detect_badges,
    is_plant_based,
    offer_rank_key,
    parse_unit_price,
    strip_accents,
)
from backend.models import FlyerDeal, LufaStatus, ProductOffer

LUFA_BASE = "https://montreal.lufa.com"
LUFA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "en-CA,en;q=0.9,fr-CA;q=0.8",
}

ESTRIE_PUPS = {
    "st-elie": {
        "key": "st-elie",
        "name": "Familiprix — St-Élie (Rte 220)",
        "address": "Route 220 (Chemin de Saint-Élie), Sherbrooke (Saint-Élie-d'Orford), QC",
        "match_tokens": ["st-elie", "saint-elie", "familiprix", "220"],
        "typical_delivery_weekday": 3,
        "typical_pickup_hours": "2:00 PM – 8:00 PM (confirm in Lufa account)",
        "market_close_rule": "Market closes at 11:59 PM the night before delivery",
    },
    "magog": {
        "key": "magog",
        "name": "123Zero — Magog",
        "address": "123Zero, Magog, QC",
        "match_tokens": ["123zero", "123 zero", "magog"],
        "typical_delivery_weekday": 3,
        "typical_pickup_hours": "2:00 PM – 6:00 PM (confirm in Lufa account)",
        "market_close_rule": "Market closes at 11:59 PM the night before delivery",
    },
}

LUFA_SAVINGS_TARGET_CATEGORIES = {
    "vegetables": "Vegetables",
    "fruits": "Fruits",
    "plant-based alternatives": "Meat/Dairy Alternatives",
}


def _parse_float(val) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        f = float(str(val).replace("$", "").replace(",", ".").strip())
        return round(f, 2) if f > 0 else None
    except (ValueError, TypeError):
        return None


def _estimate_next_basket(preferred_key: str) -> LufaStatus:
    pup = ESTRIE_PUPS.get(preferred_key, ESTRIE_PUPS["st-elie"])
    now = datetime.now()
    days_ahead = (pup["typical_delivery_weekday"] - now.weekday()) % 7
    if days_ahead == 0 and now.hour >= 14:
        days_ahead = 7
    next_date = now + timedelta(days=days_ahead)
    close_date = next_date - timedelta(days=1)

    return LufaStatus(
        authenticated=False,
        next_basket_date=f"{next_date.strftime('%A, %b %d, %Y')} (estimated)",
        basket_status="Not signed in — add LUFA_EMAIL & LUFA_PASSWORD to .env for live basket status",
        pickup_location=pup["name"],
        pickup_address=pup["address"],
        pickup_hours=pup["typical_pickup_hours"],
        market_close_info=f"Est. closes {close_date.strftime('%A, %b %d')} at 11:59 PM ({pup['market_close_rule']})",
        available_pups=[
            {"key": v["key"], "name": v["name"], "address": v["address"]}
            for v in ESTRIE_PUPS.values()
        ],
        note="Showing your saved Estrie pick-up point estimate. Add Lufa credentials in .env to pull live basket date, exact pick-up point, and live marketplace prices.",
    )


class LufaClient:
    """Authenticated Lufa Farms client for basket status, live catalog search, and Savings deals."""

    def __init__(self):
        self._client: Optional[httpx.AsyncClient] = None
        self._authenticated: bool = False
        self._cached_status: Optional[LufaStatus] = None
        self._catalog_products: list[dict] = []
        self._catalog_market_date: Optional[str] = None
        self._catalog_fetched_at: float = 0.0

    async def ensure_login(self) -> bool:
        if self._authenticated and self._client is not None:
            return True

        email = settings.lufa_email
        password = settings.lufa_password
        if not email or not password:
            return False

        client = httpx.AsyncClient(timeout=25, follow_redirects=True, headers=LUFA_HEADERS)
        try:
            login_page = await client.get(f"{LUFA_BASE}/en/login")
            soup = BeautifulSoup(login_page.text, "html.parser")
            csrf_input = soup.select_one('input[name="YII_CSRF_TOKEN"], input[name="_csrf"], input[name="csrf_token"]')
            payload = {
                "LoginForm[user_email]": email,
                "LoginForm[password]": password,
                "LoginForm[rememberMe]": "1",
            }
            if csrf_input and csrf_input.get("name") and csrf_input.get("value"):
                payload[csrf_input["name"]] = csrf_input["value"]

            resp = await client.post(f"{LUFA_BASE}/en/login", data=payload)
            body_low = resp.text.lower()
            if resp.status_code == 200 and ("logout" in body_low or "/en/account" in body_low or "my basket" in body_low):
                self._client = client
                self._authenticated = True
                return True
        except Exception:
            pass

        await client.aclose()
        return False

    async def load_catalog(self, force_refresh: bool = False) -> list[dict]:
        """Fetch and cache Lufa's full live marketplace catalog via /en/superMarket/getAllProducts."""
        now = time.time()
        if not force_refresh and self._catalog_products and (now - self._catalog_fetched_at) < 900:
            return self._catalog_products

        logged_in = await self.ensure_login()
        if not logged_in or not self._client:
            return []

        try:
            resp = await self._client.get(
                f"{LUFA_BASE}/en/superMarket/getAllProducts",
                headers={"X-Requested-With": "XMLHttpRequest"},
            )
            if resp.status_code != 200:
                return self._catalog_products
            data = resp.json()
            raw_prods = data.get("products") or {}
            self._catalog_market_date = data.get("market_date")
            if isinstance(raw_prods, dict):
                self._catalog_products = [p for p in raw_prods.values() if isinstance(p, dict)]
            elif isinstance(raw_prods, list):
                self._catalog_products = [p for p in raw_prods if isinstance(p, dict)]
            self._catalog_fetched_at = now
        except Exception:
            pass

        return self._catalog_products

    async def get_basket_status(self) -> LufaStatus:
        """Fetch live next basket date, dropoff location (St-Élie / Magog), and market close info."""
        logged_in = await self.ensure_login()
        if not logged_in or not self._client:
            return _estimate_next_basket(settings.lufa_preferred_pup)

        try:
            resp = await self._client.get(f"{LUFA_BASE}/en/marketplace")
            html = resp.text
            soup = BeautifulSoup(html, "html.parser")
            text = soup.get_text(" ", strip=True)
            norm = strip_accents(text)

            pup_name = None
            pup_addr = None
            pup_hours = None
            for pup in ESTRIE_PUPS.values():
                if any(tok in norm for tok in pup["match_tokens"]):
                    pup_name = pup["name"]
                    pup_addr = pup["address"]
                    pup_hours = pup["typical_pickup_hours"]
                    break

            if not pup_name:
                m_pup = re.search(r"(?:pick-?up\s*point|point\s*de\s*cueillette)\s*:?\s*([^\n|•]{4,70})", text, re.I)
                if m_pup:
                    pup_name = m_pup.group(1).strip()

            next_date = None
            m_date = re.search(
                r"(?:next\s*(?:basket|delivery)|prochain\s*panier|delivery\s*on)\s*:?\s*([A-Za-z]+,?\s+[A-Za-z]+\s+\d{1,2}(?:,?\s+\d{4})?)",
                text,
                re.I,
            )
            if m_date:
                next_date = m_date.group(1).strip()

            close_info = None
            m_close = re.search(
                r"(?:market\s*closes?|march[eé]\s*ferme|order\s*before|closes?\s*in)\s*:?\s*([^\n|•]{4,80})",
                text,
                re.I,
            )
            if m_close:
                close_info = m_close.group(0).strip()

            fallback = _estimate_next_basket(settings.lufa_preferred_pup)
            self._cached_status = LufaStatus(
                authenticated=True,
                next_basket_date=next_date or self._catalog_market_date or fallback.next_basket_date,
                basket_status="Connected to your Lufa Farms account",
                pickup_location=pup_name or fallback.pickup_location,
                pickup_address=pup_addr or fallback.pickup_address,
                pickup_hours=pup_hours or fallback.pickup_hours,
                market_close_info=close_info or fallback.market_close_info,
                available_pups=fallback.available_pups,
            )
            return self._cached_status
        except Exception as exc:
            status = _estimate_next_basket(settings.lufa_preferred_pup)
            status.note = f"Lufa login succeeded, but dashboard parsing fell back to estimate ({exc})."
            return status

    def _product_to_fields(self, p: dict) -> Optional[dict]:
        title = (p.get("p_name") or "").strip()
        if not title:
            return None

        reg_price = _parse_float(p.get("price"))
        cur_price = _parse_float(p.get("current_price")) or reg_price
        if cur_price is None:
            return None

        orig_price = reg_price if (reg_price and reg_price > cur_price) else None
        disc_raw = _parse_float(p.get("discount"))
        discount_pct = int(round(disc_raw)) if (disc_raw and disc_raw > 0) else None
        if discount_pct is None and orig_price and orig_price > cur_price:
            discount_pct = int(round((1 - cur_price / orig_price) * 100))

        weight = str(p.get("weight") or "").strip()
        unit = str(p.get("unit") or "").strip()
        extra_size = f"{weight} {unit}".strip() if weight and weight != "0" else ""
        size_text, unit_price, unit_label, unit_kind = parse_unit_price(cur_price, title, extra_size)

        badges = detect_badges(
            title=title,
            brand=p.get("s_name"),
            store="lufa",
            price=cur_price,
            original_price=orig_price,
            discount_pct=discount_pct,
            is_flyer=bool(discount_pct),
        )
        if str(p.get("is_organic") or "0") == "1" and "Organic" not in badges:
            badges.insert(0, "Organic")

        pid = p.get("p_id")
        prod_url = f"{LUFA_BASE}/en/marketplace?product={pid}" if pid else f"{LUFA_BASE}/en/marketplace"
        img = p.get("image_url") or ""
        if img and img.startswith("/"):
            img = f"{LUFA_BASE}{img}"

        return {
            "pid": pid,
            "title": title,
            "brand": (p.get("s_name") or "").strip() or None,
            "cat_na": (p.get("cat_na") or "").strip(),
            "sub_na": (p.get("sub_na") or "").strip(),
            "price": cur_price,
            "original_price": orig_price,
            "discount_pct": discount_pct,
            "size_text": size_text,
            "unit_price": unit_price,
            "unit_price_label": unit_label,
            "unit_kind": unit_kind,
            "badges": badges,
            "url": prod_url,
            "image_url": img or None,
        }

    async def search_product(self, queries: list[str], max_results: int = 8) -> list[ProductOffer]:
        """Search all live Lufa marketplace products with bilingual matching & plant-based filtering."""
        products = await self.load_catalog()
        if not products:
            return []

        primary_query = queries[0] if queries else ""
        norm_queries = [strip_accents(q) for q in queries if q and q.strip()]
        candidates: list[ProductOffer] = []

        for p in products:
            if str(p.get("gift") or "0") == "1":
                continue
            title = (p.get("p_name") or "").strip()
            brand = (p.get("s_name") or "").strip()
            cat = (p.get("cat_na") or "").strip()
            sub = (p.get("sub_na") or "").strip()
            tags = str(p.get("tags") or "")

            hay = strip_accents(f"{title} {sub} {cat} {brand} {tags}")
            # Require at least one query variant's words to all appear in hay
            matched = False
            for nq in norm_queries:
                words = [w for w in re.split(r"\W+", nq) if len(w) >= 2]
                if words and all(w in hay for w in words):
                    matched = True
                    break
            if not matched:
                continue

            if not is_plant_based(f"{title} {cat}", brand, primary_query):
                continue

            f = self._product_to_fields(p)
            if not f:
                continue

            candidates.append(
                ProductOffer(
                    store="lufa",
                    store_label=STORE_LABELS["lufa"],
                    title=f["title"],
                    brand=f["brand"],
                    price=f["price"],
                    original_price=f["original_price"],
                    discount_pct=f["discount_pct"],
                    size_text=f["size_text"],
                    unit_price=f["unit_price"],
                    unit_price_label=f["unit_price_label"],
                    unit_kind=f["unit_kind"],
                    url=f["url"],
                    image_url=f["image_url"],
                    source="catalog",
                    badges=f["badges"],
                )
            )

        candidates.sort(key=lambda o: offer_rank_key(o, primary_query))
        return candidates[:max_results]

    async def get_savings_deals(self) -> tuple[list[FlyerDeal], Optional[dict]]:
        """
        Return Lufa Savings (discounted) products from:
          - Vegetables > Savings
          - Fruits > Savings
          - Plant-Based Alternatives > Savings
        """
        products = await self.load_catalog()
        if not products:
            return [], None

        today_str = datetime.now().strftime("%Y-%m-%d")
        market_date = self._catalog_market_date or today_str
        deals: list[FlyerDeal] = []

        for p in products:
            if str(p.get("gift") or "0") == "1":
                continue

            is_on_sale = bool(p.get("on_sale")) or ((_parse_float(p.get("discount")) or 0) > 0)
            if not is_on_sale:
                continue

            cat_low = (p.get("cat_na") or "").strip().lower()
            if cat_low not in LUFA_SAVINGS_TARGET_CATEGORIES:
                continue

            f = self._product_to_fields(p)
            if not f:
                continue

            # Refine into our 6 flyer categories (e.g. Herbs inside Vegetables, Plant Milks / Tofu inside Plant-Based Alternatives)
            refined = classify_flyer_deal(f"{f['title']} {f['sub_na']}", f["brand"])
            category = refined or LUFA_SAVINGS_TARGET_CATEGORIES[cat_low]

            deals.append(
                FlyerDeal(
                    id=f"lufa-{f['pid']}",
                    store="lufa",
                    store_label="Lufa",
                    flyer_name="Lufa Marketplace Savings",
                    valid_from=today_str,
                    valid_to=market_date,
                    is_upcoming=False,
                    name=f["title"],
                    brand=f["brand"],
                    price=f["price"],
                    original_price=f["original_price"],
                    discount_pct=f["discount_pct"],
                    size_text=f["size_text"],
                    unit_price=f["unit_price"],
                    unit_price_label=f["unit_price_label"],
                    category=category,
                    badges=f["badges"],
                    image_url=f["image_url"],
                    url=f["url"],
                )
            )

        flyer_meta = {
            "id": "lufa-savings",
            "store": "lufa",
            "store_label": "Lufa",
            "merchant": "Lufa Farms",
            "name": "Marketplace Savings (Veggies, Fruits & Plant-Based)",
            "valid_from": today_str,
            "valid_to": market_date,
            "is_upcoming": False,
        } if deals else None

        return deals, flyer_meta


lufa_client = LufaClient()
