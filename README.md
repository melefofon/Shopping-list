# 🌱 Estrie Plant-Based Grocery & Flyer Planner

On-demand grocery price comparator and weekly flyer deal finder for **Avril, IGA, Provigo, Maxi, and Lufa Farms** (tailored to Sherbrooke / St-Élie & Magog, QC).

## Features
- **5-Store Price Comparison Grid**: Search your shopping list across **Avril** (live catalog + flyer), **IGA** (Voilà live catalog + flyer), **Provigo** & **Maxi** (Flipp flyers/search + direct store links), and **Lufa Farms** (authenticated marketplace + basket status).
- **Normalized Unit Pricing**: Automatically parses package sizes (`g`, `kg`, `lb`, `ml`, `L`, multi-packs) into `$/100g` or `$/100ml`.
- **Best Store & Multi-Store Split Calculator**: Computes single-store totals, optimal 2-store split, and lowest-per-item split with exact `$` savings.
- **Bilingual (FR/EN) Search & Strict Plant-Based Filter**: Automatically translates queries (e.g., `oat milk` ↔ `boisson avoine`) and excludes dairy, meat, fish, and eggs when searching generic terms (`butter`, `yogurt`, `sausage`, `cheese`).
- **Badges & Deal Intelligence**: Surfaces `Organic`, `Local (Québec)`, `Sale`, and `🔥 Real Deal / All-Time Low` indicators backed by **Google Sheets** price history (plus local cache).
- **2-Way Google Keep Sync**: Read your Keep shopping list, one-click add flyer deals back to Keep, and push per-store split checklists (`🛒 Maxi`, `🛒 Avril`, etc.) back to Keep (with manual paste/copy fallback).
- **Lufa Farms Basket Banner**: Displays next basket date, Estrie pick-up point (**Familiprix Rte 220 St-Élie** or **123Zero Magog**), and market close info.
- **Weekly Flyers Browser**: Pulls current Quebec flyers for fresh produce & plant-based items filtered by **Fruits, Vegetables, Herbs, Tofu/Tempeh/Seitan, Plant Milks, Meat/Dairy Alternatives**, sortable by `% off`, price, or unit price.

---

## Quick Start (Local)

1. **Create your `.env` file** (never committed to Git):
   ```powershell
   Copy-Item .env.example .env
   ```
   Edit `.env` to add your optional credentials (Lufa, Google Keep, Google Sheets). The app works immediately even without credentials (using manual list mode + local price history + live Avril/IGA/Flipp data).

2. **Start the local web app**:
   ```powershell
   .\.venv\Scripts\uvicorn.exe backend.main:app --reload
   ```
   Open **http://127.0.0.1:8000** in your browser.

---

## Setting Up Integrations Safely

### 1. Lufa Farms (`.env` only — never commit!)
Add your Lufa login to `.env`:
```env
LUFA_EMAIL=you@example.com
LUFA_PASSWORD=your-password
LUFA_PREFERRED_PUP=st-elie   # or magog
```

### 2. Google Keep (`gkeepapi` Master Token)
1. Follow the `gkeepapi` / `gpsoauth` master-token flow once to obtain an `aas_et/...` master token for your Google account.
2. Add to `.env`:
   ```env
   KEEP_EMAIL=you@gmail.com
   KEEP_MASTER_TOKEN=aas_et/...
   KEEP_NOTE_TITLE=Shopping List
   ```

### 3. Google Sheets Price History
1. Create a Google Sheet and copy its ID from the URL (`https://docs.google.com/spreadsheets/d/<SHEET_ID>/edit`).
2. Create a Google Cloud Service Account, download its JSON key, and share your Google Sheet (Editor access) with the service account's email address.
3. Add `GOOGLE_SHEET_ID` and `GOOGLE_SHEETS_CREDENTIALS_FILE=path/to/key.json` to `.env`.

---

## Deploying to GitHub (GitHub Pages + On-Demand Actions)

1. Initialize and push this repo to GitHub (`.gitignore` protects `.env` and credentials).
2. In your GitHub repo: **Settings → Pages → Source: GitHub Actions**.
3. In **Settings → Secrets and variables → Actions**, add any secrets you want (`KEEP_EMAIL`, `KEEP_MASTER_TOKEN`, `LUFA_EMAIL`, `LUFA_PASSWORD`, `GOOGLE_SHEET_ID`, `GOOGLE_SHEETS_CREDENTIALS_JSON`).
4. Go to **Actions → Update Grocery & Flyer Dashboard (On Demand) → Run workflow** whenever you want to refresh your live GitHub Pages dashboard!
