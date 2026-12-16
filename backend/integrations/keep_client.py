from typing import Any, Optional
import gkeepapi

from backend.config import STORE_LABELS, settings
from backend.models import KeepStatus

STORE_HEADER_PREFIX = "🛒 "
STORE_HEADERS_LOWER = {f"{STORE_HEADER_PREFIX}{label}".lower() for label in STORE_LABELS.values()}


def _clean_item_query(text: str) -> str:
    """Strip previously appended ' — Product ($X.XX)' details to recover the base shopping item."""
    return (text or "").split(" — ")[0].strip()


class KeepIntegration:
    """
    2-way Google Keep integration via gkeepapi (using a Google Master Token).
    Gracefully falls back when credentials are not configured so manual paste always works.
    """

    def __init__(self):
        self._keep: Optional[gkeepapi.Keep] = None
        self._connected: bool = False
        self._last_error: str = ""

    def _connect(self) -> bool:
        if self._connected and self._keep is not None:
            return True

        email = settings.keep_email
        token = settings.keep_master_token
        if not email or not token:
            self._last_error = "KEEP_EMAIL / KEEP_MASTER_TOKEN not set in .env (using manual list mode)."
            return False

        try:
            keep = gkeepapi.Keep()
            keep.authenticate(email, token)
            self._keep = keep
            self._connected = True
            self._last_error = ""
            return True
        except Exception as exc:
            self._connected = False
            self._last_error = f"Google Keep auth failed: {exc}"
            return False

    def _find_shopping_note(self, title: Optional[str] = None):
        if not self._keep:
            return None
        target = (title or settings.keep_note_title).strip().lower()
        notes = list(self._keep.find(archived=False, trashed=False))
        for n in notes:
            if (n.title or "").strip().lower() == target:
                return n
        for n in notes:
            if target in (n.title or "").strip().lower():
                return n
        return None

    def get_status(self) -> KeepStatus:
        ok = self._connect()
        if not ok or not self._keep:
            return KeepStatus(
                connected=False,
                note_title=settings.keep_note_title,
                item_count=0,
                message=self._last_error,
            )
        try:
            self._keep.sync()
            items = self.read_shopping_list()
            return KeepStatus(
                connected=True,
                note_title=settings.keep_note_title,
                item_count=len(items),
                message=f"Connected to Keep note '{settings.keep_note_title}'",
            )
        except Exception as exc:
            return KeepStatus(
                connected=False,
                note_title=settings.keep_note_title,
                item_count=0,
                message=f"Sync error: {exc}",
            )

    def read_shopping_list(self, note_title: Optional[str] = None) -> list[str]:
        """Read unchecked items from the main Google Keep shopping list (skipping store group headers)."""
        if not self._connect() or not self._keep:
            return []

        self._keep.sync()
        note = self._find_shopping_note(note_title)
        if not note:
            return []

        items: list[str] = []
        if isinstance(note, gkeepapi.node.List):
            for li in note.unchecked:
                raw = (li.text or "").strip()
                if not raw:
                    continue
                # Skip top-level store group headers like "🛒 Maxi"
                if raw.lower() in STORE_HEADERS_LOWER or raw.startswith(STORE_HEADER_PREFIX):
                    continue
                clean = _clean_item_query(raw)
                if clean:
                    items.append(clean)
        else:
            for line in (note.text or "").splitlines():
                clean = line.strip().lstrip("-*•[] ").strip()
                if clean and not clean.startswith(STORE_HEADER_PREFIX):
                    items.append(_clean_item_query(clean))
        return items

    def add_item_to_keep(self, item_text: str, note_title: Optional[str] = None) -> tuple[bool, str]:
        """One-click add a flyer deal or item back to the user's Google Keep shopping list."""
        if not self._connect() or not self._keep:
            return False, self._last_error or "Google Keep is not connected."

        try:
            self._keep.sync()
            title = note_title or settings.keep_note_title
            note = self._find_shopping_note(title)
            if not note:
                note = self._keep.createList(title, [(item_text, False)])
            elif isinstance(note, gkeepapi.node.List):
                existing = {_clean_item_query(li.text or "").lower() for li in note.unchecked}
                if _clean_item_query(item_text).lower() not in existing:
                    note.add(item_text.strip(), False)
            else:
                note.text = f"{note.text.rstrip()}\n- {item_text.strip()}".strip()

            self._keep.sync()
            return True, f"Added '{item_text}' to Google Keep note '{title}'."
        except Exception as exc:
            return False, f"Failed to add to Google Keep: {exc}"

    def push_split_lists(
        self,
        store_buckets: dict[str, list[Any]],
        note_title: Optional[str] = None,
    ) -> tuple[bool, str, list[str]]:
        """
        Organize the MAIN Google Keep shopping list into indented store sections:
          ☐ 🛒 Avril
              ☐ spinach — ... ($2.99)
          ☐ 🛒 Maxi
              ☐ tofu — ... ($3.00)
        Moves matching items from the main list under their assigned store header instead
        of creating separate Keep notes.
        """
        if not self._connect() or not self._keep:
            return False, self._last_error or "Google Keep is not connected.", []

        try:
            self._keep.sync()
            title = note_title or settings.keep_note_title
            note = self._find_shopping_note(title)
            if not note:
                note = self._keep.createList(title, [])

            if not isinstance(note, gkeepapi.node.List):
                return False, f"Keep note '{title}' is a text note, not a checklist. Convert it to checkboxes in Keep first.", []

            # Index existing unchecked items so we can move them under store headers
            existing_headers: dict[str, gkeepapi.node.ListItem] = {}
            existing_items_by_key: dict[str, gkeepapi.node.ListItem] = {}

            for li in list(note.items):
                txt = (li.text or "").strip()
                low = txt.lower()
                if low in STORE_HEADERS_LOWER or txt.startswith(STORE_HEADER_PREFIX):
                    existing_headers[low] = li
                elif not li.checked and txt:
                    key = _clean_item_query(txt).lower()
                    existing_items_by_key[key] = li

            organized_summary: list[str] = []

            for store_id, entries in store_buckets.items():
                if not entries:
                    continue
                label = STORE_LABELS.get(store_id, store_id.title())
                header_text = f"{STORE_HEADER_PREFIX}{label}"
                header_key = header_text.lower()

                header = existing_headers.get(header_key)
                if header is None:
                    header = note.add(header_text, False)
                    existing_headers[header_key] = header
                else:
                    header.checked = False
                    if header.parent_item is not None:
                        header.parent_item.dedent(header)

                moved_or_added = 0
                for entry in entries:
                    if isinstance(entry, dict):
                        query_text = str(entry.get("query") or "").strip()
                        display_text = str(entry.get("label") or query_text).strip()
                    else:
                        display_text = str(entry).strip()
                        query_text = _clean_item_query(display_text)

                    if not display_text:
                        continue

                    item_key = query_text.lower()
                    li = existing_items_by_key.get(item_key)

                    if li is not None:
                        # Detach from any previous store header before moving
                        if li.parent_item is not None and li.parent_item.id != header.id:
                            li.parent_item.dedent(li)
                        li.text = display_text
                        li.checked = False
                        if li.parent_item is None or li.parent_item.id != header.id:
                            header.indent(li)
                    else:
                        new_li = note.add(display_text, False)
                        header.indent(new_li)
                        existing_items_by_key[item_key] = new_li

                    moved_or_added += 1

                organized_summary.append(f"{header_text} ({moved_or_added} items)")

            self._keep.sync()
            return (
                True,
                f"Organized '{title}' in Google Keep with {len(organized_summary)} store group(s)!",
                organized_summary,
            )
        except Exception as exc:
            return False, f"Failed to organize Google Keep list: {exc}", []


keep_client = KeepIntegration()
