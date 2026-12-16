import asyncio
from typing import Optional
from urllib.parse import quote_plus

from backend.config import STORE_LABELS, STORES
from backend.intelligence import expand_bilingual_queries, offer_rank_key, strip_accents
from backend.models import ComparisonRow, ProductOffer
from backend.scrapers.avril import search_avril
from backend.scrapers.flipp import STORE_SEARCH_URLS, search_flipp_items
from backend.scrapers.iga import search_iga_voila
from backend.scrapers.lufa import lufa_client


def _merge_candidates(
    catalog_list: list[ProductOffer],
    flyer_list: list[ProductOffer],
    query: str,
    max_results: int = 8,
) -> list[ProductOffer]:
    combined = (catalog_list or []) + (flyer_list or [])
    deduped: list[ProductOffer] = []
    seen: set[str] = set()
    for o in combined:
        k = f"{strip_accents(o.title)}:{o.price}"
        if k not in seen:
            seen.add(k)
            deduped.append(o)
    deduped.sort(key=lambda o: offer_rank_key(o, query))
    return deduped[:max_results]


def _make_search_link_offer(store: str, query: str) -> ProductOffer:
    url = STORE_SEARCH_URLS[store].format(q=quote_plus(query))
    return ProductOffer(
        store=store,
        store_label=STORE_LABELS[store],
        title=f"Search '{query}' on {STORE_LABELS[store]}",
        price=None,
        url=url,
        source="search_link",
        badges=[],
    )


async def search_single_store(
    store: str,
    query: str,
    postal_code: str,
    max_results: int = 10,
) -> list[ProductOffer]:
    """Re-search a single store with a refined query (e.g. 'fresh cauliflower' or 'chou-fleur frais')."""
    # Use the user's exact refined query first, plus bilingual variants
    expanded = expand_bilingual_queries(query)
    queries = [query.strip()] + [q for q in expanded if strip_accents(q) != strip_accents(query)]

    if store == "avril":
        cat, flipp = await asyncio.gather(
            search_avril(queries, max_results=max_results),
            search_flipp_items(queries, postal_code, {"avril"}, max_per_store=max_results),
            return_exceptions=True,
        )
        return _merge_candidates(
            cat if isinstance(cat, list) else [],
            flipp.get("avril", []) if isinstance(flipp, dict) else [],
            query,
            max_results=max_results,
        )

    if store == "iga":
        cat, flipp = await asyncio.gather(
            search_iga_voila(queries, max_results=max_results),
            search_flipp_items(queries, postal_code, {"iga"}, max_per_store=max_results),
            return_exceptions=True,
        )
        return _merge_candidates(
            cat if isinstance(cat, list) else [],
            flipp.get("iga", []) if isinstance(flipp, dict) else [],
            query,
            max_results=max_results,
        )

    if store in ("provigo", "maxi"):
        flipp = await search_flipp_items(queries, postal_code, {store}, max_per_store=max_results)
        return _merge_candidates([], flipp.get(store, []), query, max_results=max_results)

    if store == "lufa":
        return await lufa_client.search_product(queries, max_results=max_results)

    return []


async def search_item_across_stores(
    query: str,
    postal_code: str,
    sem: asyncio.Semaphore,
) -> ComparisonRow:
    """Search one shopping list item across Avril, IGA, Provigo, Maxi, and Lufa in parallel."""
    bilingual_queries = expand_bilingual_queries(query)

    async with sem:
        avril_task = search_avril(bilingual_queries)
        iga_task = search_iga_voila(bilingual_queries)
        lufa_task = lufa_client.search_product(bilingual_queries)
        flipp_task = search_flipp_items(
            bilingual_queries,
            postal_code=postal_code,
            target_stores={"avril", "iga", "provigo", "maxi"},
        )
        avril_cat, iga_cat, lufa_cat, flipp_offers = await asyncio.gather(
            avril_task, iga_task, lufa_task, flipp_task, return_exceptions=True
        )

    avril_list = avril_cat if isinstance(avril_cat, list) else []
    iga_list = iga_cat if isinstance(iga_cat, list) else []
    lufa_list = lufa_cat if isinstance(lufa_cat, list) else []
    flipp_map = flipp_offers if isinstance(flipp_offers, dict) else {}

    alternatives: dict[str, list[ProductOffer]] = {
        "avril": _merge_candidates(avril_list, flipp_map.get("avril", []), query),
        "iga": _merge_candidates(iga_list, flipp_map.get("iga", []), query),
        "provigo": _merge_candidates([], flipp_map.get("provigo", []), query),
        "maxi": _merge_candidates([], flipp_map.get("maxi", []), query),
        "lufa": lufa_list,
    }

    offers: dict[str, Optional[ProductOffer]] = {}
    for store in STORES:
        if alternatives[store]:
            offers[store] = alternatives[store][0]
        else:
            offers[store] = _make_search_link_offer(store, bilingual_queries[0])

    priced = [(s, o) for s, o in offers.items() if o is not None and o.price is not None]
    best_by_price = min(priced, key=lambda x: x[1].price)[0] if priced else None

    unit_priced = [(s, o) for s, o in priced if o.unit_price is not None]
    best_by_unit = min(unit_priced, key=lambda x: x[1].unit_price)[0] if unit_priced else best_by_price

    return ComparisonRow(
        query=query,
        bilingual_queries=bilingual_queries,
        offers=offers,
        alternatives=alternatives,
        best_store_by_price=best_by_price,
        best_store_by_unit=best_by_unit,
        selected_store=best_by_unit or best_by_price,
    )


async def search_shopping_list(items: list[str], postal_code: str) -> list[ComparisonRow]:
    clean_items = [it.strip() for it in items if it and it.strip()]
    sem = asyncio.Semaphore(5)
    return await asyncio.gather(
        *[search_item_across_stores(it, postal_code, sem) for it in clean_items]
    )
