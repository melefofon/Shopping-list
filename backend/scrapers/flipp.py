import asyncio
from datetime import datetime, timezone
import re
from typing import Optional
from urllib.parse import quote_plus

import httpx

from backend.config import STORE_LABELS
from backend.intelligence import (
    classify_flyer_deal,
    clean_display_title,
    detect_badges,
    is_plant_based,
    offer_rank_key,
    parse_unit_price,
    strip_accents,
)
from backend.models import FlyerDeal, ProductOffer

FLIPP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "fr-CA,fr;q=0.9,en;q=0.8",
}

MERCHANT_MAP = {
    "avril": "avril",
    "iga": "iga",
    "provigo": "provigo",
    "maxi": "maxi",
}

STORE_SEARCH_URLS = {
    "avril": "https://avril.ca/en/catalogsearch/result/?q={q}",
    "iga": "https://voila.ca/products/search?q={q}",
    "provigo": "https://www.provigo.ca/en/search?search-bar={q}",
    "maxi": "https://www.maxi.ca/en/search?search-bar={q}",
    "lufa": "https://montreal.lufa.com/en/marketplace",
}


def map_merchant_to_store(merchant_name: str) -> Optional[str]:
    low = strip_accents(merchant_name or "")
    for key, store_id in MERCHANT_MAP.items():
        if key in low:
            return store_id
    return None


def parse_price_float(raw) -> Optional[float]:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return round(float(raw), 2) if raw > 0 else None
    s = str(raw).strip().replace(",", ".")
    # Handle "2/$5" or "2/5.00"
    m_multi = re.search(r"(\d+)\s*/\s*\$?\s*(\d+(?:\.\d+)?)", s)
    if m_multi:
        qty = int(m_multi.group(1))
        tot = float(m_multi.group(2))
        if qty > 0:
            return round(tot / qty, 2)
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if m:
        val = float(m.group(1))
        return round(val, 2) if val > 0 else None
    return None


def _is_weekly_flyer(flyer: dict) -> bool:
    name = strip_accents(flyer.get("name") or "")
    # Skip catering / holiday dessert brochures when a real weekly flyer exists
    skip_terms = ("catering", "traiteur", "desserts", "recevoir", "noel", "fetes")
    if any(t in name for t in skip_terms):
        return False
    return True


async def fetch_weekly_flyer_deals(
    postal_code: str,
    include_upcoming: bool = False,
) -> tuple[list[FlyerDeal], list[dict]]:
    """
    Fetch weekly flyers for Avril, IGA, Provigo, and Maxi from Flipp for the given postal code.
    Returns (filtered produce & plant-based deals, flyer metadata list).
    """
    pc = postal_code.replace(" ", "").upper()
    url = f"https://backflipp.wishabi.com/flipp/flyers?locale=fr-ca&postal_code={pc}"

    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers=FLIPP_HEADERS) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        flyers = resp.json().get("flyers", [])

        now = datetime.now(timezone.utc)
        selected_flyers: list[dict] = []
        seen_store_period: set[tuple[str, bool]] = set()

        for f in flyers:
            store_id = map_merchant_to_store(f.get("merchant") or "")
            if not store_id or not _is_weekly_flyer(f):
                continue

            valid_from_str = f.get("valid_from")
            is_upcoming = False
            if valid_from_str:
                try:
                    vf = datetime.fromisoformat(valid_from_str)
                    if vf.tzinfo is None:
                        vf = vf.replace(tzinfo=timezone.utc)
                    is_upcoming = vf > now
                except ValueError:
                    pass

            if is_upcoming and not include_upcoming:
                continue

            key = (store_id, is_upcoming)
            if key in seen_store_period:
                continue
            seen_store_period.add(key)
            selected_flyers.append({
                "id": f.get("id"),
                "store": store_id,
                "store_label": STORE_LABELS[store_id],
                "merchant": f.get("merchant"),
                "name": f.get("name") or "Weekly Flyer",
                "valid_from": f.get("valid_from"),
                "valid_to": f.get("valid_to"),
                "is_upcoming": is_upcoming,
            })

        async def _load_flyer_items(fmeta: dict) -> list[FlyerDeal]:
            fid = fmeta["id"]
            detail_url = f"https://backflipp.wishabi.com/flipp/flyers/{fid}?locale=fr-ca"
            try:
                r = await client.get(detail_url)
                if r.status_code != 200:
                    return []
                items = r.json().get("items", [])
            except Exception:
                return []

            deals: list[FlyerDeal] = []
            seen_names: set[str] = set()
            for it in items:
                name = (it.get("name") or "").strip()
                if not name:
                    continue
                price = parse_price_float(it.get("price") or it.get("price_text"))
                if price is None:
                    continue

                brand = (it.get("brand") or "").strip() or None
                category = classify_flyer_deal(name, brand)
                if not category:
                    continue

                dedup_key = f"{fmeta['store']}:{strip_accents(name)}:{price}"
                if dedup_key in seen_names:
                    continue
                seen_names.add(dedup_key)

                discount_raw = it.get("discount")
                discount_pct: Optional[int] = None
                if discount_raw is not None:
                    try:
                        d_int = int(round(float(discount_raw)))
                        if 0 < d_int < 95:
                            discount_pct = d_int
                    except (ValueError, TypeError):
                        pass

                orig_price: Optional[float] = None
                if discount_pct:
                    orig_price = round(price / (1.0 - discount_pct / 100.0), 2)

                size_text, unit_price, unit_label, _ = parse_unit_price(price, name)
                badges = detect_badges(
                    title=name,
                    brand=brand,
                    store=fmeta["store"],
                    price=price,
                    original_price=orig_price,
                    discount_pct=discount_pct,
                    is_flyer=True,
                )

                display_name = clean_display_title(name)
                short_q = re.sub(r"\s+", " ", display_name).strip()[:60]
                store_url = STORE_SEARCH_URLS[fmeta["store"]].format(q=quote_plus(short_q))

                deals.append(
                    FlyerDeal(
                        id=f"flipp-{fid}-{it.get('id')}",
                        store=fmeta["store"],
                        store_label=fmeta["store_label"],
                        flyer_name=fmeta["name"],
                        valid_from=fmeta["valid_from"],
                        valid_to=fmeta["valid_to"],
                        is_upcoming=fmeta["is_upcoming"],
                        name=display_name,
                        brand=brand,
                        price=price,
                        original_price=orig_price,
                        discount_pct=discount_pct,
                        size_text=size_text,
                        unit_price=unit_price,
                        unit_price_label=unit_label,
                        category=category,
                        badges=badges,
                        image_url=it.get("cutout_image_url"),
                        url=store_url,
                    )
                )
            return deals

        batches = await asyncio.gather(*[_load_flyer_items(fm) for fm in selected_flyers])
        all_deals = [deal for batch in batches for deal in batch]
        return all_deals, selected_flyers


async def search_flipp_items(
    queries: list[str],
    postal_code: str,
    target_stores: set[str],
    max_per_store: int = 8,
) -> dict[str, list[ProductOffer]]:
    """
    Search Flipp across bilingual query variants and return ranked plant-based offers per target store.
    """
    pc = postal_code.replace(" ", "").upper()
    primary_query = queries[0] if queries else ""
    by_store: dict[str, list[ProductOffer]] = {}
    seen_keys: set[str] = set()

    async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers=FLIPP_HEADERS) as client:
        async def _search_one(q: str) -> list[dict]:
            url = f"https://backflipp.wishabi.com/flipp/items/search?locale=fr-ca&postal_code={pc}&q={quote_plus(q)}"
            try:
                r = await client.get(url)
                if r.status_code != 200:
                    return []
                data = r.json()
                return (data.get("items") or []) + (data.get("ecom_items") or [])
            except Exception:
                return []

        results = await asyncio.gather(*[_search_one(q) for q in queries[:3]])

    for items in results:
        for it in items:
            store_id = map_merchant_to_store(it.get("merchant_name") or it.get("merchant") or "")
            if not store_id or store_id not in target_stores:
                continue

            name = (it.get("name") or "").strip()
            if not name:
                continue
            if not is_plant_based(name):
                continue

            price = parse_price_float(it.get("current_price") or it.get("price"))
            if price is None:
                continue

            dedup = f"{store_id}:{strip_accents(name)}:{price}"
            if dedup in seen_keys:
                continue
            seen_keys.add(dedup)

            orig_price = parse_price_float(it.get("original_price"))
            discount_pct: Optional[int] = None
            if orig_price and orig_price > price:
                discount_pct = int(round((1 - price / orig_price) * 100))

            extra_size = it.get("post_price_text") or ""
            size_text, unit_price, unit_label, unit_kind = parse_unit_price(price, name, extra_size)
            badges = detect_badges(
                title=name,
                store=store_id,
                price=price,
                original_price=orig_price,
                discount_pct=discount_pct,
                is_flyer=True,
            )

            display_name = clean_display_title(name)
            short_q = re.sub(r"\s+", " ", display_name).strip()[:60]
            item_url = it.get("item_url") or STORE_SEARCH_URLS[store_id].format(q=quote_plus(short_q))

            offer = ProductOffer(
                store=store_id,
                store_label=STORE_LABELS[store_id],
                title=display_name,
                price=price,
                original_price=orig_price,
                discount_pct=discount_pct,
                size_text=size_text,
                unit_price=unit_price,
                unit_price_label=unit_label,
                unit_kind=unit_kind,
                url=item_url,
                image_url=it.get("clean_image_url") or it.get("clipping_image_url"),
                source="flyer",
                badges=badges,
            )
            by_store.setdefault(store_id, []).append(offer)

    for store_id, offers in by_store.items():
        offers.sort(key=lambda o: offer_rank_key(o, primary_query))
        by_store[store_id] = offers[:max_per_store]

    return by_store
