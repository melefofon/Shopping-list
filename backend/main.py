from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.config import ROOT_DIR, STORES, STORE_LABELS, settings
from backend.intelligence import compute_split_summary
from backend.integrations.keep_client import keep_client
from backend.integrations.sheets_history import price_history
from backend.scrapers.aggregator import search_shopping_list, search_single_store
from backend.scrapers.flipp import fetch_weekly_flyer_deals
from backend.scrapers.lufa import ESTRIE_PUPS, _estimate_next_basket, lufa_client

app = FastAPI(title="Quebec Plant-Based Grocery & Flyer Planner", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIR = ROOT_DIR / "frontend"


class CompareRequest(BaseModel):
    items: list[str]
    postal_code: Optional[str] = None
    optimize_by: str = "unit"  # "unit" | "price"
    save_history: bool = True


class AddToKeepRequest(BaseModel):
    item: str
    note_title: Optional[str] = None


class PushSplitRequest(BaseModel):
    store_buckets: dict[str, list[dict | str]]
    note_title: Optional[str] = None


class SingleStoreSearchRequest(BaseModel):
    store: str
    query: str
    postal_code: Optional[str] = None


@app.get("/api/status")
async def get_status(preferred_pup: Optional[str] = None):
    lufa_status = await lufa_client.get_basket_status()
    if not lufa_status.authenticated and preferred_pup in ESTRIE_PUPS:
        lufa_status = _estimate_next_basket(preferred_pup)

    return {
        "postal_code": settings.postal_code,
        "stores": STORES,
        "store_labels": STORE_LABELS,
        "keep": keep_client.get_status().model_dump(),
        "lufa": lufa_status.model_dump(),
        "sheets": price_history.status(),
    }


@app.get("/api/keep/list")
async def get_keep_list(note_title: Optional[str] = None):
    status = keep_client.get_status()
    if not status.connected:
        return {
            "connected": False,
            "items": [],
            "message": status.message,
        }
    items = keep_client.read_shopping_list(note_title)
    return {
        "connected": True,
        "note_title": note_title or settings.keep_note_title,
        "items": items,
        "message": f"Loaded {len(items)} item(s) from Google Keep.",
    }


@app.post("/api/keep/add")
async def add_to_keep(req: AddToKeepRequest):
    if not req.item.strip():
        raise HTTPException(status_code=400, detail="Item cannot be empty")
    ok, msg = keep_client.add_item_to_keep(req.item.strip(), req.note_title)
    return {"ok": ok, "message": msg}


@app.post("/api/keep/push-split")
async def push_split_to_keep(req: PushSplitRequest):
    ok, msg, pushed = keep_client.push_split_lists(req.store_buckets, req.note_title)
    return {"ok": ok, "message": msg, "pushed_notes": pushed}


@app.post("/api/compare")
async def compare_shopping_list(req: CompareRequest):
    if not req.items:
        raise HTTPException(status_code=400, detail="Shopping list is empty")

    postal_code = (req.postal_code or settings.postal_code).replace(" ", "").upper()
    rows = await search_shopping_list(req.items, postal_code)

    saved_count = 0
    if req.save_history:
        saved_count = price_history.record_comparison_rows(rows)

    split = compute_split_summary(rows, optimize_by=req.optimize_by)
    return {
        "postal_code": postal_code,
        "optimize_by": req.optimize_by,
        "saved_history_rows": saved_count,
        "rows": [r.model_dump() for r in rows],
        "split": split.model_dump(),
    }


@app.post("/api/search-store")
async def search_one_store(req: SingleStoreSearchRequest):
    if req.store not in STORES:
        raise HTTPException(status_code=400, detail=f"Unknown store: {req.store}")
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")
    pc = (req.postal_code or settings.postal_code).replace(" ", "").upper()
    results = await search_single_store(req.store, req.query.strip(), pc, max_results=10)
    return {
        "store": req.store,
        "store_label": STORE_LABELS[req.store],
        "query": req.query.strip(),
        "results": [r.model_dump() for r in results],
    }


@app.get("/api/flyers")
async def get_weekly_flyers(
    postal_code: Optional[str] = Query(default=None),
    include_upcoming: bool = Query(default=True),
):
    pc = (postal_code or settings.postal_code).replace(" ", "").upper()
    deals, flyers = await fetch_weekly_flyer_deals(pc, include_upcoming=include_upcoming)
    lufa_deals, lufa_meta = await lufa_client.get_savings_deals()
    if lufa_deals:
        deals.extend(lufa_deals)
    if lufa_meta:
        flyers.append(lufa_meta)
    price_history.annotate_flyer_deals(deals)
    return {
        "postal_code": pc,
        "flyers": flyers,
        "deal_count": len(deals),
        "deals": [d.model_dump() for d in deals],
    }


@app.get("/api/history")
async def get_price_history(limit: int = Query(default=100, le=500)):
    records = price_history.get_all_history()
    return {
        "status": price_history.status(),
        "count": len(records),
        "records": records[-limit:],
    }


# Serve static frontend files
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def serve_index():
    return FileResponse(FRONTEND_DIR / "index.html")
