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


def _parse_dollar(text: str) -> Optional[float]:
    m = re.search(r"(\d+(?:[.,]\d{1,2})?)", text.replace("\xa0", " "))
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    return round(val, 2) if val > 0 else None


async def search_avril(queries: list[str], max_results: int = 8) -> list[ProductOffer]:
    """Search Avril.ca live catalog using bilingual query variants and plant-based filtering."""
    candidates: list[ProductOffer] = []
    seen_urls: set[str] = set()
    primary_query = queries[0] if queries else ""

    async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers=HEADERS) as client:
        for q in queries[:2]:
            url = f"https://avril.ca/en/catalogsearch/result/?q={quote_plus(q)}"
            try:
                resp = await client.get(url)
                if resp.status_code != 200:
                    continue
            except Exception:
                continue

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.select(".product-item")
            for card in cards[:16]:
                link_el = card.select_one("a.product-item-link")
                if not link_el:
                    continue
                title = link_el.get_text(" ", strip=True)
                href = link_el.get("href") or url
                if href in seen_urls:
                    continue

                brand_el = card.select_one(".product-brand, .brand, .product-item-brand")
                brand = brand_el.get_text(" ", strip=True) if brand_el else None

                if not is_plant_based(title, brand, q):
                    continue

                special_el = card.select_one(".special-price .price")
                old_el = card.select_one(".old-price .price")
                price_el = special_el or card.select_one(".price")
                if not price_el:
                    continue
                price = _parse_dollar(price_el.get_text(strip=True))
                if price is None:
                    continue

                orig_price = _parse_dollar(old_el.get_text(strip=True)) if old_el else None
                discount_pct = (
                    int(round((1 - price / orig_price) * 100))
                    if orig_price and orig_price > price
                    else None
                )

                size_el = card.select_one(".product-format, .product-weight, .format")
                extra_size = size_el.get_text(" ", strip=True) if size_el else ""
                size_text, unit_price, unit_label, unit_kind = parse_unit_price(
                    price, f"{title} {card.get_text(' ', strip=True)[:180]}", extra_size
                )

                img_el = card.select_one("img.product-image-photo, img")
                img_url = img_el.get("src") if img_el else None

                badges = detect_badges(
                    title=title,
                    brand=brand,
                    store="avril",
                    price=price,
                    original_price=orig_price,
                    discount_pct=discount_pct,
                )

                seen_urls.add(href)
                candidates.append(
                    ProductOffer(
                        store="avril",
                        store_label=STORE_LABELS["avril"],
                        title=title,
                        brand=brand,
                        price=price,
                        original_price=orig_price,
                        discount_pct=discount_pct,
                        size_text=size_text,
                        unit_price=unit_price,
                        unit_price_label=unit_label,
                        unit_kind=unit_kind,
                        url=href,
                        image_url=img_url,
                        source="catalog",
                        badges=badges,
                    )
                )
            if len(candidates) >= max_results:
                break

    candidates.sort(key=lambda o: offer_rank_key(o, primary_query))
    return candidates[:max_results]
