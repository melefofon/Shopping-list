import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

DATA_DIR = ROOT_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)


class Settings:
    def reload(self) -> None:
        load_dotenv(ROOT_DIR / ".env", override=True)

    @property
    def postal_code(self) -> str:
        self.reload()
        return os.getenv("POSTAL_CODE", "J1R0A1").replace(" ", "").upper()

    @property
    def keep_email(self) -> str:
        return os.getenv("KEEP_EMAIL", "").strip()

    @property
    def keep_master_token(self) -> str:
        return os.getenv("KEEP_MASTER_TOKEN", "").strip()

    @property
    def keep_note_title(self) -> str:
        return os.getenv("KEEP_NOTE_TITLE", "Shopping List").strip()

    @property
    def lufa_email(self) -> str:
        return os.getenv("LUFA_EMAIL", "").strip()

    @property
    def lufa_password(self) -> str:
        return os.getenv("LUFA_PASSWORD", "").strip()

    @property
    def lufa_preferred_pup(self) -> str:
        return os.getenv("LUFA_PREFERRED_PUP", "st-elie").strip().lower()

    @property
    def sheets_credentials_file(self) -> str:
        return os.getenv("GOOGLE_SHEETS_CREDENTIALS_FILE", "").strip()

    @property
    def sheets_credentials_json(self) -> str:
        return os.getenv("GOOGLE_SHEETS_CREDENTIALS_JSON", "").strip()

    @property
    def google_sheet_id(self) -> str:
        return os.getenv("GOOGLE_SHEET_ID", "").strip()

    @property
    def google_sheet_worksheet(self) -> str:
        return os.getenv("GOOGLE_SHEET_WORKSHEET", "PriceHistory").strip()

    @property
    def google_sheets_webhook_url(self) -> str:
        return os.getenv("GOOGLE_SHEETS_WEBHOOK_URL", "").strip()


settings = Settings()

STORES = ["avril", "iga", "provigo", "maxi", "lufa"]
STORE_LABELS = {
    "avril": "Avril",
    "iga": "IGA",
    "provigo": "Provigo",
    "maxi": "Maxi",
    "lufa": "Lufa",
}
