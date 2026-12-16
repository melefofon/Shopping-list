from datetime import datetime
import json
from pathlib import Path
from statistics import median
from typing import Optional

import gspread
import httpx
from google.oauth2.service_account import Credentials

from backend.config import DATA_DIR, settings
from backend.intelligence import strip_accents
from backend.models import ComparisonRow, FlyerDeal

LOCAL_HISTORY_FILE = DATA_DIR / "price_history.json"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
SHEET_HEADERS = [
    "date",
    "query_key",
    "store",
    "product_title",
    "price",
    "unit_price",
    "unit_price_label",
    "size",
    "is_sale",
    "url",
]


class PriceHistoryStore:
    """
    Saves observed prices to Google Sheets (via Apps Script Webhook OR Service Account)
    AND a local JSON cache. Computes 'Real Deal' / 'All-Time Low' indicators.
    """

    def __init__(self):
        self._sheet = None
        self._sheet_connected = False
        self._last_error = ""

    def _has_webhook(self) -> bool:
        return bool(settings.google_sheets_webhook_url)

    def _connect_sheet(self):
        if self._sheet_connected and self._sheet is not None:
            return self._sheet

        sheet_id = settings.google_sheet_id
        if not sheet_id:
            self._last_error = "Google Sheets not configured (using local price history cache)."
            return None

        try:
            creds = None
            if settings.sheets_credentials_json:
                info = json.loads(settings.sheets_credentials_json)
                creds = Credentials.from_service_account_info(info, scopes=SCOPES)
            elif settings.sheets_credentials_file and Path(settings.sheets_credentials_file).exists():
                creds = Credentials.from_service_account_file(settings.sheets_credentials_file, scopes=SCOPES)
            else:
                self._last_error = "Google Sheets credentials not configured (using local cache)."
                return None

            gc = gspread.authorize(creds)
            sh = gc.open_by_key(sheet_id)
            ws_name = settings.google_sheet_worksheet
            try:
                ws = sh.worksheet(ws_name)
            except gspread.WorksheetNotFound:
                ws = sh.add_worksheet(title=ws_name, rows=2000, cols=len(SHEET_HEADERS))
                ws.append_row(SHEET_HEADERS)

            first_row = ws.row_values(1)
            if not first_row:
                ws.append_row(SHEET_HEADERS)

            self._sheet = ws
            self._sheet_connected = True
            self._last_error = ""
            return ws
        except Exception as exc:
            self._sheet_connected = False
            self._last_error = f"Google Sheets connection failed: {exc}"
            return None

    def _load_local(self) -> list[dict]:
        if not LOCAL_HISTORY_FILE.exists():
            return []
        try:
            return json.loads(LOCAL_HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _save_local(self, records: list[dict]) -> None:
        LOCAL_HISTORY_FILE.write_text(
            json.dumps(records[-5000:], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_all_history(self) -> list[dict]:
        if self._has_webhook():
            try:
                r = httpx.get(settings.google_sheets_webhook_url, timeout=15, follow_redirects=True)
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, list):
                        return data
                    if isinstance(data, dict) and isinstance(data.get("records"), list):
                        return data["records"]
            except Exception as exc:
                self._last_error = f"Webhook read failed (using local cache): {exc}"

        ws = self._connect_sheet()
        if ws is not None:
            try:
                rows = ws.get_all_records()
                if rows:
                    return rows
            except Exception:
                pass
        return self._load_local()

    def status(self) -> dict:
        local_count = len(self._load_local())
        if self._has_webhook():
            return {
                "sheets_connected": True,
                "mode": "webhook",
                "sheet_id": None,
                "worksheet": settings.google_sheet_worksheet,
                "local_records": local_count,
                "message": "Connected to Google Sheets (Apps Script Webhook)",
            }

        ws = self._connect_sheet()
        return {
            "sheets_connected": ws is not None,
            "mode": "service_account" if ws is not None else "local",
            "sheet_id": settings.google_sheet_id or None,
            "worksheet": settings.google_sheet_worksheet,
            "local_records": local_count,
            "message": "Connected to Google Sheets" if ws is not None else self._last_error,
        }

    def record_comparison_rows(self, rows: list[ComparisonRow]) -> int:
        """Append today's observed prices to Google Sheets and local cache, and annotate Real Deal badges."""
        history = self.get_all_history()
        today = datetime.now().strftime("%Y-%m-%d")

        hist_prices: dict[str, list[float]] = {}
        for h in history:
            qk = strip_accents(str(h.get("query_key") or ""))
            try:
                p = float(h.get("unit_price") or h.get("price") or 0)
            except (ValueError, TypeError):
                p = 0.0
            if qk and p > 0:
                hist_prices.setdefault(qk, []).append(p)

        new_records: list[dict] = []
        sheet_rows: list[list] = []

        for row in rows:
            qk = strip_accents(row.query)
            past = hist_prices.get(qk, [])
            med = median(past) if len(past) >= 2 else None
            min_seen = min(past) if past else None

            for store_id, offer in row.offers.items():
                if not offer or offer.price is None or offer.source == "search_link":
                    continue

                metric = offer.unit_price if offer.unit_price is not None else offer.price
                if med and metric and med > 0:
                    diff_pct = round(((metric - med) / med) * 100.0, 1)
                    offer.deal_vs_avg_pct = diff_pct
                    if min_seen is not None and metric <= min_seen and diff_pct <= -5:
                        offer.deal_indicator = f"All-Time Low ({int(round(diff_pct))}%)"
                    elif diff_pct <= -15:
                        offer.deal_indicator = f"Real Deal ({int(round(diff_pct))}%)"
                    elif diff_pct <= -5:
                        offer.deal_indicator = f"Good Price ({int(round(diff_pct))}%)"
                    elif diff_pct >= 15:
                        offer.deal_indicator = f"Above Avg (+{int(round(diff_pct))}%)"
                elif offer.discount_pct and offer.discount_pct >= 20:
                    offer.deal_indicator = f"Real Deal (-{offer.discount_pct}%)"

                rec = {
                    "date": today,
                    "query_key": row.query,
                    "store": store_id,
                    "product_title": offer.title,
                    "price": offer.price,
                    "unit_price": offer.unit_price or "",
                    "unit_price_label": offer.unit_price_label or "",
                    "size": offer.size_text or "",
                    "is_sale": "Sale" in offer.badges,
                    "url": offer.url,
                }
                new_records.append(rec)
                sheet_rows.append([rec[k] for k in SHEET_HEADERS])

        if new_records:
            local = self._load_local()
            local.extend(new_records)
            self._save_local(local)

            if self._has_webhook():
                try:
                    httpx.post(
                        settings.google_sheets_webhook_url,
                        json={"headers": SHEET_HEADERS, "rows": sheet_rows},
                        timeout=15,
                        follow_redirects=True,
                    )
                except Exception as exc:
                    self._last_error = f"Webhook write failed (saved locally): {exc}"
            else:
                ws = self._connect_sheet()
                if ws is not None:
                    try:
                        ws.append_rows(sheet_rows, value_input_option="USER_ENTERED")
                    except Exception as exc:
                        self._last_error = f"Sheet write failed (saved locally): {exc}"

        return len(new_records)

    def annotate_flyer_deals(self, deals: list[FlyerDeal]) -> None:
        """Annotate flyer deals with Real Deal indicator using discount % or historical median."""
        history = self.get_all_history()
        hist_by_title: dict[str, list[float]] = {}
        for h in history:
            tk = strip_accents(str(h.get("product_title") or h.get("query_key") or ""))[:40]
            try:
                p = float(h.get("price") or 0)
            except (ValueError, TypeError):
                p = 0.0
            if tk and p > 0:
                hist_by_title.setdefault(tk, []).append(p)

        for d in deals:
            if d.price is None:
                continue
            tk = strip_accents(d.name)[:40]
            past = hist_by_title.get(tk, [])
            if len(past) >= 2:
                med = median(past)
                diff_pct = ((d.price - med) / med) * 100.0
                if d.price <= min(past) and diff_pct <= -5:
                    d.deal_indicator = f"All-Time Low ({int(round(diff_pct))}%)"
                    continue
                if diff_pct <= -15:
                    d.deal_indicator = f"Real Deal ({int(round(diff_pct))}%)"
                    continue
            if d.discount_pct and d.discount_pct >= 25:
                d.deal_indicator = f"Real Deal (-{d.discount_pct}%)"
            elif d.discount_pct and d.discount_pct >= 15:
                d.deal_indicator = f"Good Deal (-{d.discount_pct}%)"


price_history = PriceHistoryStore()
