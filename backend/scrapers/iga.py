import re
from typing import Optional
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from backend.config import STORE_LABELS
from backend.intelligence import detect_badges, is_plant_based, offer_rank_key, parse_unit_price
from backend.models import ProductOffer

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "en-CA,en;q=0.9,fr-CA;q=0.8",
}


def _parse_price(text: str) -> Optional[float]:
    m = re.search(r"\$\s*(\d+(?:[.,]\d{1,2})?)", text)
    if not m:
        m = re.search(r"(\d+(?:[.,]\d{1,2})?)\s*\$", text)
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    return round(val, 2) if val > 0 else None


async def search_iga_voila(queries: list[str], max_results: int = 8) -> list[ProductOffer]:
    """Search IGA Quebec's Voilà online catalog with bilingual queries and plant-based filtering."""
    candidates: list[ProductOffer] = []
    seen_hrefs: set[str] = set()
    primary_query = queries[0] if queries else ""

    async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers=HEADERS) as client:
        for q in queries[:2]:
            url = f"https://voila.ca/products/search?q={quote_plus(q)}"
            try:
                resp = await client.get(url)
                if resp.status_code != 200:
                    continue
            except Exception:
                continue

            soup = BeautifulSoup(resp.text, "html.parser")
            links = soup.select('a[data-test="fop-product-link"]')

            for a in links[:24]:
                href = a.get("href") or ""
                if not href or href in seen_hrefs:
                    continue
                seen_hrefs.add(href)

                title = a.get_text(" ", strip=True)
                if not title or not is_plant_based(title, query=q):
                    continue

                card = a.find_parent(attrs={"data-test": "fop-wrapper"}) or a.find_parent("div", class_=re.compile(r"product|fop", re.I)) or a.parent.parent
                card_text = card.get_text(" ", strip=True) if card else ""

                price_el = card.select_one('[data-test="fop-price"]') if card else None
                price = _parse_price(price_el.get_text(" ", strip=True)) if price_el else _parse_price(card_text)
                if price is None:
                    continue

                orig_el = card.select_one('[data-test="fop-original-price"]') if card else None
                orig_price = _parse_price(orig_el.get_text(" ", strip=True)) if orig_el else None
                discount_pct = (
                    int(round((1 - price / orig_price) * 100))
                    if orig_price and orig_price > price
                    else None
                )

                size_text, unit_price, unit_label, unit_kind = parse_unit_price(price, f"{title} {card_text[:120]}")
                badges = detect_badges(
                    title=title,
                    store="iga",
                    price=price,
                    original_price=orig_price,
                    discount_pct=discount_pct,
                )

                full_url = f"https://voila.ca{href}" if href.startswith("/") else href
                img_el = card.select_one("img") if card else None
                img_url = img_el.get("src") if img_el else None

                candidates.append(
                    ProductOffer(
                        store="iga",
                        store_label=STORE_LABELS["iga"],
                        title=title,
                        price=price,
                        original_price=orig_price,
                        discount_pct=discount_pct,
                        size_text=size_text,
                        unit_price=unit_price,
                        unit_price_label=unit_label,
                        unit_kind=unit_kind,
                        url=full_url,
                        image_url=img_url,
                        source="catalog",
                        badges=badges,
                    )
                )
            if len(candidates) >= max_results:
                break

    candidates.sort(key=lambda o: offer_rank_key(o, primary_query))
    return candidates[:max_results]
