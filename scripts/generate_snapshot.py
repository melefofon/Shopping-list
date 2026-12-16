"""
On-demand static snapshot generator for GitHub Pages (docs/).
Reads your shopping list from Google Keep (or falls back to default items),
compares prices across Avril, IGA, Provigo, Maxi, and Lufa, logs prices to
Google Sheets, fetches weekly produce & plant-based flyers, and writes docs/snapshot.json.
"""
import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from backend.config import STORES, STORE_LABELS, settings
from backend.intelligence import compute_split_summary
from backend.integrations.keep_client import keep_client
from backend.integrations.sheets_history import price_history
from backend.scrapers.aggregator import search_shopping_list
from backend.scrapers.flipp import fetch_weekly_flyer_deals
from backend.scrapers.lufa import lufa_client

DEFAULT_ITEMS = [
    "tofu",
    "oat milk",
    "butter",
    "yogurt",
    "sausage",
    "avocados",
    "spinach",
    "blueberries",
]


async def main():
    docs_dir = ROOT_DIR / "docs"
    static_dst = docs_dir / "static"
    docs_dir.mkdir(exist_ok=True)
    if static_dst.exists():
        shutil.rmtree(static_dst)

    # Copy frontend assets into docs/ so GitHub Pages serves them directly
    frontend_dir = ROOT_DIR / "frontend"
    shutil.copy2(frontend_dir / "index.html", docs_dir / "index.html")
    static_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(frontend_dir / "styles.css", static_dst / "styles.css")
    shutil.copy2(frontend_dir / "app.js", static_dst / "app.js")

    postal_code = settings.postal_code
    keep_status = keep_client.get_status()
    items = keep_client.read_shopping_list() if keep_status.connected else []
    if not items:
        env_items = os.getenv("SNAPSHOT_ITEMS", "").strip()
        items = [x.strip() for x in env_items.split(",") if x.strip()] if env_items else DEFAULT_ITEMS

    print(f"[Snapshot] Postal code: {postal_code} | Items ({len(items)}): {items}")

    lufa_status = await lufa_client.get_basket_status()
    rows = await search_shopping_list(items, postal_code)
    saved_count = price_history.record_comparison_rows(rows)
    split = compute_split_summary(rows, optimize_by="unit")

    deals, flyers = await fetch_weekly_flyer_deals(postal_code, include_upcoming=True)
    lufa_deals, lufa_meta = await lufa_client.get_savings_deals()
    if lufa_deals:
        deals.extend(lufa_deals)
    if lufa_meta:
        flyers.append(lufa_meta)
    price_history.annotate_flyer_deals(deals)

    snapshot = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "postal_code": postal_code,
        "items": items,
        "status": {
            "postal_code": postal_code,
            "stores": STORES,
            "store_labels": STORE_LABELS,
            "keep": keep_status.model_dump(),
            "lufa": lufa_status.model_dump(),
            "sheets": price_history.status(),
        },
        "comparison": {
            "postal_code": postal_code,
            "optimize_by": "unit",
            "saved_history_rows": saved_count,
            "rows": [r.model_dump() for r in rows],
            "split": split.model_dump(),
        },
        "flyers": {
            "postal_code": postal_code,
            "flyers": flyers,
            "deal_count": len(deals),
            "deals": [d.model_dump() for d in deals],
        },
    }

    out_path = docs_dir / "snapshot.json"
    out_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[Snapshot] Wrote {out_path} ({len(rows)} grid rows, {len(deals)} flyer deals, {saved_count} history rows saved)")


if __name__ == "__main__":
    asyncio.run(main())
