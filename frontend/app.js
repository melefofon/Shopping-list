const STORES = ["avril", "iga", "provigo", "maxi", "lufa"];
const STORE_LABELS = { avril: "Avril", iga: "IGA", provigo: "Provigo", maxi: "Maxi", lufa: "Lufa" };
const FLYER_CATEGORIES = [
  "Fruits",
  "Vegetables",
  "Herbs",
  "Tofu/Tempeh/Seitan",
  "Plant Milks",
  "Meat/Dairy Alternatives",
];

const state = {
  isStaticMode: false,
  postalCode: "J1R0A1",
  optimizeBy: "unit",
  rows: [],
  split: null,
  selectedStores: {}, // query -> storeId
  swapContext: null,  // { rowIndex, storeId }
  flyers: [],
  flyerDeals: [],
  flyerPeriodFilter: "current", // "current" | "upcoming" | "all"
  flyerDateFilter: "all",       // "all" | "YYYY-MM-DD|YYYY-MM-DD"
  flyerStoreFilter: "all",
  flyerCategoryFilter: "all",
  flyerSort: "discount",
  flyerSearch: "",
};

const $ = (id) => document.getElementById(id);

function showToast(msg, duration = 3200) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add("hidden"), duration);
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getActivePostalCode() {
  const sel = $("postalSelect").value;
  if (sel === "CUSTOM") {
    return ($("postalCustom").value || "J1R0A1").replace(/\s+/g, "").toUpperCase();
  }
  return sel;
}

function badgeHtml(badge) {
  if (badge === "Organic") return `<span class="badge badge-organic">🌿 Organic</span>`;
  if (badge === "Local (Québec)") return `<span class="badge badge-local">⚜️ Local (QC)</span>`;
  if (badge === "Sale") return `<span class="badge badge-sale">🏷️ Sale</span>`;
  return `<span class="badge">${escapeHtml(badge)}</span>`;
}

// ---------------------------------------------------------------------------
// Initialization (Live FastAPI or Static GitHub Pages Snapshot)
// ---------------------------------------------------------------------------
async function initApp() {
  bindEvents();
  try {
    const res = await fetch("/api/status");
    if (!res.ok) throw new Error("No backend");
    const data = await res.json();
    applyStatus(data);
  } catch {
    // Fallback to static snapshot.json (GitHub Pages mode)
    await loadStaticSnapshot();
  }
}

async function loadStaticSnapshot() {
  try {
    const res = await fetch("./snapshot.json");
    if (!res.ok) throw new Error("No snapshot");
    const snap = await res.json();
    state.isStaticMode = true;
    $("snapshotBanner").classList.remove("hidden");
    $("snapshotDate").textContent = snap.generated_at || "recent";
    if (snap.status) applyStatus(snap.status);
    if (snap.items && snap.items.length) {
      $("shoppingListInput").value = snap.items.join("\n");
    }
    if (snap.comparison) {
      state.rows = snap.comparison.rows || [];
      state.split = snap.comparison.split || null;
      initSelectedStoresFromRows();
      renderComparison();
    }
    if (snap.flyers) {
      state.flyers = snap.flyers.flyers || [];
      state.flyerDeals = snap.flyers.deals || [];
      $("flyerCountBadge").textContent = state.flyerDeals.length;
      populateFlyerDateDropdown();
      renderFlyers();
    }
  } catch {
    showToast("Backend not running. Start locally with uvicorn backend.main:app", 5000);
  }
}

function applyStatus(data) {
  state.postalCode = data.postal_code || "J1R0A1";
  const keepPill = $("keepPill");
  if (data.keep?.connected) {
    keepPill.textContent = `Keep: Connected (${data.keep.item_count})`;
    keepPill.className = "pill pill-ok";
  } else {
    keepPill.textContent = "Keep: Manual mode";
    keepPill.className = "pill pill-warn";
    keepPill.title = data.keep?.message || "Configure KEEP_EMAIL & KEEP_MASTER_TOKEN in .env";
  }

  const sheetsPill = $("sheetsPill");
  if (data.sheets?.sheets_connected) {
    sheetsPill.textContent = "Sheets: Connected";
    sheetsPill.className = "pill pill-ok";
  } else {
    sheetsPill.textContent = `History: Local (${data.sheets?.local_records || 0})`;
    sheetsPill.className = "pill pill-muted";
    sheetsPill.title = data.sheets?.message || "Configure Google Sheets in .env";
  }

  renderLufaBanner(data.lufa);
}

function renderLufaBanner(lufa) {
  if (!lufa) return;
  $("lufaDot").classList.toggle("connected", !!lufa.authenticated);
  $("lufaNextDate").textContent = lufa.next_basket_date || "Check Lufa account";
  $("lufaPup").textContent = lufa.pickup_location || "Familiprix — St-Élie (Rte 220)";
  $("lufaClose").textContent = lufa.market_close_info || "11:59 PM night before delivery";
  $("lufaNote").textContent = lufa.note || lufa.basket_status || "";
}

// ---------------------------------------------------------------------------
// Shopping List & 5-Store Comparison
// ---------------------------------------------------------------------------
async function loadFromKeep() {
  if (state.isStaticMode) {
    showToast("Keep sync runs in local mode or via GitHub Actions.");
    return;
  }
  $("btnLoadKeep").disabled = true;
  try {
    const res = await fetch("/api/keep/list");
    const data = await res.json();
    if (!data.connected) {
      showToast(data.message || "Google Keep not connected — edit the list manually.");
      return;
    }
    if (data.items.length === 0) {
      showToast(`Keep note '${data.note_title}' has no unchecked items.`);
      return;
    }
    $("shoppingListInput").value = data.items.join("\n");
    showToast(data.message);
  } catch (err) {
    showToast("Failed to load from Keep: " + err.message);
  } finally {
    $("btnLoadKeep").disabled = false;
  }
}

async function runComparison() {
  if (state.isStaticMode) {
    showToast("Live search runs in local mode. Showing snapshot data.");
    return;
  }
  const items = $("shoppingListInput")
    .value.split("\n")
    .map((s) => s.trim())
    .filter(Boolean);

  if (!items.length) {
    showToast("Add at least one item to your shopping list.");
    return;
  }

  $("btnCompare").disabled = true;
  $("compareStatus").textContent = `Searching Avril, IGA, Provigo, Maxi & Lufa for ${items.length} item(s)…`;

  try {
    const res = await fetch("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        items,
        postal_code: getActivePostalCode(),
        optimize_by: $("optimizeSelect").value,
        save_history: true,
      }),
    });
    const data = await res.json();
    state.rows = data.rows || [];
    state.split = data.split || null;
    state.optimizeBy = data.optimize_by;
    initSelectedStoresFromRows();
    renderComparison();
    $("compareStatus").textContent = `Done! Compared ${state.rows.length} items across 5 stores (${data.saved_history_rows} prices logged to history).`;
  } catch (err) {
    $("compareStatus").textContent = "Error: " + err.message;
  } finally {
    $("btnCompare").disabled = false;
  }
}

function initSelectedStoresFromRows() {
  state.selectedStores = {};
  const useTwo = state.split?.best_two_store_split?.assignments;
  for (const row of state.rows) {
    if (useTwo && useTwo[row.query]) {
      state.selectedStores[row.query] = useTwo[row.query];
    } else if (row.selected_store) {
      state.selectedStores[row.query] = row.selected_store;
    }
  }
}

function renderComparison() {
  if (!state.rows.length) return;
  $("splitSection").classList.remove("hidden");
  $("gridSection").classList.remove("hidden");
  renderSplitCalculator();
  renderPriceGrid();
}

function renderSplitCalculator() {
  const split = state.split;
  if (!split) return;

  const two = split.best_two_store_split;
  const all = split.best_all_store_split;

  // Compute user's currently selected custom split total
  let customTotal = 0;
  let customMatched = 0;
  const buckets = {};
  for (const row of state.rows) {
    const s = state.selectedStores[row.query];
    const offer = s ? row.offers[s] : null;
    if (s && offer && offer.price != null) {
      customTotal += offer.price;
      customMatched += 1;
      buckets[s] = buckets[s] || [];
      buckets[s].push(`${row.query} ($${offer.price.toFixed(2)})`);
    }
  }

  $("splitHighlights").innerHTML = `
    <div class="split-box featured">
      <div class="split-box-label">Best 2-Store Split</div>
      <div class="split-box-main">${two ? `$${two.total.toFixed(2)}` : "—"}</div>
      <div class="split-box-sub">${
        two
          ? `<strong>${two.store_labels.join(" + ")}</strong> (${two.matched_count}/${state.rows.length} matched${
              two.savings_vs_best_single > 0 ? ` · Save <strong>$${two.savings_vs_best_single.toFixed(2)}</strong>` : ""
            })`
          : "Not enough matched items"
      }</div>
    </div>
    <div class="split-box">
      <div class="split-box-label">Lowest-Per-Item (All Stores)</div>
      <div class="split-box-main">${all ? `$${all.total.toFixed(2)}` : "—"}</div>
      <div class="split-box-sub">${
        all
          ? `${all.store_labels.join(", ")} (${all.matched_count}/${state.rows.length} matched${
              all.savings_vs_best_single > 0 ? ` · Save $${all.savings_vs_best_single.toFixed(2)}` : ""
            })`
          : "—"
      }</div>
    </div>
    <div class="split-box">
      <div class="split-box-label">Your Current Selection</div>
      <div class="split-box-main">$${customTotal.toFixed(2)}</div>
      <div class="split-box-sub">${customMatched}/${state.rows.length} items assigned across ${Object.keys(buckets).length} store(s)</div>
    </div>
  `;

  $("singleStoreBar").innerHTML = (split.single_store_totals || [])
    .map(
      (st) => `
      <div class="store-total-chip">
        <strong>${st.store_label}</strong>: ${st.matched_count > 0 ? `$${st.total.toFixed(2)}` : "—"}
        <span class="muted">(${st.matched_count}/${st.total_items})</span>
      </div>`
    )
    .join("");

  $("activeSplitPreview").innerHTML = Object.entries(buckets)
    .map(
      ([storeId, items]) => `
      <div class="bucket-card">
        <strong>🛒 ${STORE_LABELS[storeId] || storeId} (${items.length})</strong>
        <ul>${items.map((it) => `<li>${escapeHtml(it)}</li>`).join("")}</ul>
      </div>`
    )
    .join("");
}

function renderPriceGrid() {
  const tbody = $("priceGridBody");
  const opt = state.optimizeBy;

  tbody.innerHTML = state.rows
    .map((row, rowIdx) => {
      const bestStore = opt === "unit" ? row.best_store_by_unit : row.best_store_by_price;
      const selectedStore = state.selectedStores[row.query];

      const cells = STORES.map((storeId) => {
        const offer = row.offers[storeId];
        const altCount = (row.alternatives?.[storeId] || []).length;
        const swapLabel = altCount > 1 ? `🔄 Swap (${altCount})` : "🔄 Re-search";

        if (!offer || offer.price == null || offer.source === "search_link") {
          const url = offer?.url || "#";
          return `<td>
            <div class="search-link-cell">
              <div>No live match</div>
              <div class="offer-footer">
                <a class="offer-link" href="${escapeHtml(url)}" target="_blank" rel="noopener">Search ${STORE_LABELS[storeId]} ↗</a>
                <button class="btn-swap" data-row-idx="${rowIdx}" data-store="${storeId}" type="button">🔄 Re-search</button>
              </div>
            </div>
          </td>`;
        }

        const isBest = bestStore === storeId;
        const isSelected = selectedStore === storeId;
        const badges = (offer.badges || []).map(badgeHtml).join("");
        const dealBadge = offer.deal_indicator
          ? `<span class="badge badge-deal">🔥 ${escapeHtml(offer.deal_indicator)}</span>`
          : "";

        return `<td>
          <div class="offer-cell ${isBest ? "best-value" : ""} ${isSelected ? "selected" : ""}"
               data-query="${escapeHtml(row.query)}" data-store="${storeId}">
            <div class="offer-price-row">
              <span class="offer-price">$${offer.price.toFixed(2)}</span>
              ${offer.original_price ? `<span class="offer-orig">$${offer.original_price.toFixed(2)}</span>` : ""}
              ${offer.size_text ? `<span class="muted">${escapeHtml(offer.size_text)}</span>` : ""}
            </div>
            ${offer.unit_price_label ? `<div class="offer-unit">${escapeHtml(offer.unit_price_label)}</div>` : ""}
            <div class="offer-title" title="${escapeHtml(offer.title)}">${escapeHtml(offer.title)}</div>
            <div class="offer-meta">${badges}${dealBadge}</div>
            <div class="offer-footer">
              <a class="offer-link" href="${escapeHtml(offer.url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">View ↗</a>
              <button class="btn-swap" data-row-idx="${rowIdx}" data-store="${storeId}" type="button">${swapLabel}</button>
            </div>
          </div>
        </td>`;
      }).join("");

      return `<tr>
        <td class="col-item">
          ${escapeHtml(row.query)}
          <span class="bilingual-hint">${escapeHtml((row.bilingual_queries || []).join(" · "))}</span>
        </td>
        ${cells}
      </tr>`;
    })
    .join("");

  // Click cell to assign store for split
  tbody.querySelectorAll(".offer-cell").forEach((cell) => {
    cell.addEventListener("click", () => {
      const q = cell.dataset.query;
      const s = cell.dataset.store;
      state.selectedStores[q] = s;
      renderComparison();
    });
  });

  // Click Swap / Re-search button
  tbody.querySelectorAll(".btn-swap").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openSwapModal(Number(btn.dataset.rowIdx), btn.dataset.store);
    });
  });
}

// ---------------------------------------------------------------------------
// Per-Cell Swap & Single-Store Re-Search
// ---------------------------------------------------------------------------
function openSwapModal(rowIdx, storeId) {
  const row = state.rows[rowIdx];
  if (!row) return;
  state.swapContext = { rowIdx, storeId };
  $("swapModalTitle").textContent = `${STORE_LABELS[storeId]} — "${row.query}"`;
  $("swapModalSub").textContent = `Pick another match below or refine your search for ${STORE_LABELS[storeId]} (e.g. "fresh ${row.query}").`;
  $("swapSearchInput").value = row.query;
  renderSwapOptions(row.alternatives?.[storeId] || []);
  $("swapModal").classList.remove("hidden");
  $("swapSearchInput").focus();
}

function closeSwapModal() {
  $("swapModal").classList.add("hidden");
  state.swapContext = null;
}

function renderSwapOptions(options) {
  const container = $("swapResults");
  if (!options.length) {
    container.innerHTML = `<div class="empty-state" style="padding:20px">No matches yet. Try a more specific term above (e.g. <strong>fresh cauliflower</strong> or <strong>chou-fleur</strong>) and click <strong>Re-search Store</strong>.</div>`;
    return;
  }
  container.innerHTML = options
    .map((o, idx) => {
      const badges = (o.badges || []).map(badgeHtml).join("");
      return `
      <div class="swap-option">
        <div class="swap-option-info">
          <div class="swap-option-title">${escapeHtml(o.title)}</div>
          <div class="swap-option-meta">
            <strong>$${o.price != null ? o.price.toFixed(2) : "—"}</strong>
            ${o.unit_price_label ? `<span>${escapeHtml(o.unit_price_label)}</span>` : ""}
            ${o.size_text ? `<span>(${escapeHtml(o.size_text)})</span>` : ""}
            ${badges}
            <a class="offer-link" href="${escapeHtml(o.url)}" target="_blank" rel="noopener">View ↗</a>
          </div>
        </div>
        <button class="btn btn-primary btn-sm btn-pick-swap" data-idx="${idx}" type="button">Use This</button>
      </div>`;
    })
    .join("");

  container.querySelectorAll(".btn-pick-swap").forEach((btn) => {
    btn.addEventListener("click", () => {
      const picked = options[Number(btn.dataset.idx)];
      applySwappedOffer(picked, options);
    });
  });
}

async function runSingleStoreSearch() {
  if (!state.swapContext) return;
  if (state.isStaticMode) {
    showToast("Live re-search runs in local mode.");
    return;
  }
  const { storeId } = state.swapContext;
  const query = $("swapSearchInput").value.trim();
  if (!query) return;

  $("btnRunSwapSearch").disabled = true;
  $("swapResults").innerHTML = `<div class="empty-state" style="padding:20px">Searching ${STORE_LABELS[storeId]} for "${escapeHtml(query)}"…</div>`;

  try {
    const res = await fetch("/api/search-store", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        store: storeId,
        query,
        postal_code: getActivePostalCode(),
      }),
    });
    const data = await res.json();
    renderSwapOptions(data.results || []);
  } catch (err) {
    $("swapResults").innerHTML = `<div class="empty-state">Search error: ${escapeHtml(err.message)}</div>`;
  } finally {
    $("btnRunSwapSearch").disabled = false;
  }
}

function applySwappedOffer(pickedOffer, latestOptions) {
  if (!state.swapContext || !pickedOffer) return;
  const { rowIdx, storeId } = state.swapContext;
  const row = state.rows[rowIdx];

  row.offers[storeId] = pickedOffer;
  row.alternatives = row.alternatives || {};
  row.alternatives[storeId] = latestOptions;

  // Recompute row best store by price & by unit price
  const priced = STORES.map((s) => [s, row.offers[s]]).filter(([, o]) => o && o.price != null && o.source !== "search_link");
  row.best_store_by_price = priced.length ? priced.reduce((a, b) => (a[1].price <= b[1].price ? a : b))[0] : null;
  const unitPriced = priced.filter(([, o]) => o.unit_price != null);
  row.best_store_by_unit = unitPriced.length
    ? unitPriced.reduce((a, b) => (a[1].unit_price <= b[1].unit_price ? a : b))[0]
    : row.best_store_by_price;

  // Recompute single-store totals live in split summary
  if (state.split && state.split.single_store_totals) {
    state.split.single_store_totals = STORES.map((s) => {
      let total = 0;
      let matched = 0;
      for (const r of state.rows) {
        const o = r.offers[s];
        if (o && o.price != null && o.source !== "search_link") {
          total += o.price;
          matched += 1;
        }
      }
      return {
        store: s,
        store_label: STORE_LABELS[s],
        total: Math.round(total * 100) / 100,
        matched_count: matched,
        total_items: state.rows.length,
      };
    }).sort((a, b) => b.matched_count - a.matched_count || a.total - b.total);
  }

  closeSwapModal();
  renderComparison();
  showToast(`Updated ${STORE_LABELS[storeId]} for "${row.query}" → ${pickedOffer.title}`);
}

function getSplitBuckets() {
  const buckets = {};
  for (const row of state.rows) {
    const s = state.selectedStores[row.query];
    if (!s) continue;
    const offer = row.offers[s];
    const label = offer && offer.price != null ? `${row.query} — ${offer.title} ($${offer.price.toFixed(2)})` : row.query;
    buckets[s] = buckets[s] || [];
    buckets[s].push({ query: row.query, label });
  }
  return buckets;
}

async function pushSplitToKeep() {
  const buckets = getSplitBuckets();
  if (!Object.keys(buckets).length) {
    showToast("No items assigned to stores yet.");
    return;
  }
  if (state.isStaticMode) {
    copySplitLists();
    return;
  }
  $("btnPushKeep").disabled = true;
  try {
    const res = await fetch("/api/keep/push-split", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ store_buckets: buckets }),
    });
    const data = await res.json();
    showToast(data.message || (data.ok ? "Pushed to Keep!" : "Keep not connected."));
  } catch (err) {
    showToast("Error pushing to Keep: " + err.message);
  } finally {
    $("btnPushKeep").disabled = false;
  }
}

function copySplitLists() {
  const buckets = getSplitBuckets();
  const text = Object.entries(buckets)
    .map(([s, items]) => `🛒 ${STORE_LABELS[s] || s}\n` + items.map((i) => `  - ${i.label}`).join("\n"))
    .join("\n\n");
  if (!text) {
    showToast("Nothing to copy yet.");
    return;
  }
  navigator.clipboard.writeText(text).then(() => showToast("Split lists copied to clipboard!"));
}

// ---------------------------------------------------------------------------
// Weekly Flyers (Fresh Produce & Plant-Based)
// ---------------------------------------------------------------------------
async function loadFlyers() {
  if (state.isStaticMode) {
    renderFlyers();
    return;
  }
  $("btnLoadFlyers").disabled = true;
  $("flyerGrid").innerHTML = `<div class="empty-state">Fetching current &amp; upcoming preview flyers for Avril, IGA, Provigo, Maxi &amp; Lufa Savings…</div>`;

  try {
    const pc = getActivePostalCode();
    const res = await fetch(`/api/flyers?postal_code=${encodeURIComponent(pc)}&include_upcoming=true`);
    const data = await res.json();
    state.flyers = data.flyers || [];
    state.flyerDeals = data.deals || [];
    $("flyerCountBadge").textContent = state.flyerDeals.length;
    populateFlyerDateDropdown();
    renderFlyers();
    const curCnt = state.flyerDeals.filter((d) => !d.is_upcoming).length;
    const upCnt = state.flyerDeals.filter((d) => d.is_upcoming).length;
    showToast(`Loaded ${curCnt} current deals + ${upCnt} next-week preview deals!`);
  } catch (err) {
    $("flyerGrid").innerHTML = `<div class="empty-state">Error loading flyers: ${escapeHtml(err.message)}</div>`;
  } finally {
    $("btnLoadFlyers").disabled = false;
  }
}

function formatShortDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString("en-CA", { month: "short", day: "numeric" });
}

function dealDateKey(d) {
  return `${(d.valid_from || "").slice(0, 10)}|${(d.valid_to || "").slice(0, 10)}`;
}

function populateFlyerDateDropdown() {
  const select = $("flyerDateSelect");
  const seen = new Map();
  for (const d of state.flyerDeals) {
    const key = dealDateKey(d);
    if (!seen.has(key)) {
      const label = `${formatShortDate(d.valid_from)} → ${formatShortDate(d.valid_to)} (${d.is_upcoming ? "Preview" : "Current"})`;
      seen.set(key, { key, label, is_upcoming: d.is_upcoming, count: 0 });
    }
    seen.get(key).count += 1;
  }
  const entries = [...seen.values()].sort((a, b) => Number(a.is_upcoming) - Number(b.is_upcoming) || a.key.localeCompare(b.key));
  select.innerHTML =
    `<option value="all">All Flyer Dates (${state.flyerDeals.length})</option>` +
    entries.map((e) => `<option value="${escapeHtml(e.key)}">${escapeHtml(e.label)} — ${e.count}</option>`).join("");
  state.flyerDateFilter = "all";
}

function renderFlyers() {
  // Dates summary
  if (state.flyers.length) {
    const summary = state.flyers
      .map((f) => `${f.store_label}: ${formatShortDate(f.valid_from)} → ${formatShortDate(f.valid_to)}${f.is_upcoming ? " (Preview)" : ""}`)
      .join(" · ");
    $("flyerDatesSummary").textContent = summary;
  }

  // Period filter pills (Current Week / Next Week Preview / All)
  const curCount = state.flyerDeals.filter((d) => !d.is_upcoming).length;
  const upCount = state.flyerDeals.filter((d) => d.is_upcoming).length;
  const periodOptions = [
    { id: "current", label: `📅 Current Week (${curCount})` },
    { id: "upcoming", label: `🔮 Next Week Preview (${upCount})` },
    { id: "all", label: `All Promos (${state.flyerDeals.length})` },
  ];
  $("periodFilterPills").innerHTML = periodOptions
    .map(
      (p) =>
        `<button class="filter-pill ${state.flyerPeriodFilter === p.id ? "active" : ""}" data-period="${p.id}">${p.label}</button>`
    )
    .join("");
  $("periodFilterPills").querySelectorAll(".filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.flyerPeriodFilter = btn.dataset.period;
      state.flyerDateFilter = "all";
      $("flyerDateSelect").value = "all";
      renderFlyers();
    });
  });

  // Base deals filtered by period + specific date range
  const periodDeals = state.flyerDeals.filter((d) => {
    if (state.flyerPeriodFilter === "current" && d.is_upcoming) return false;
    if (state.flyerPeriodFilter === "upcoming" && !d.is_upcoming) return false;
    if (state.flyerDateFilter !== "all" && dealDateKey(d) !== state.flyerDateFilter) return false;
    return true;
  });

  // Store filter pills
  const storeCounts = { all: periodDeals.length };
  for (const d of periodDeals) storeCounts[d.store] = (storeCounts[d.store] || 0) + 1;

  $("storeFilterPills").innerHTML = ["all", "avril", "iga", "provigo", "maxi", "lufa"]
    .map((s) => {
      const label = s === "all" ? "All Stores" : STORE_LABELS[s];
      return `<button class="filter-pill ${state.flyerStoreFilter === s ? "active" : ""}" data-store="${s}">${label} (${storeCounts[s] || 0})</button>`;
    })
    .join("");

  $("storeFilterPills").querySelectorAll(".filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.flyerStoreFilter = btn.dataset.store;
      renderFlyers();
    });
  });

  // Category filter pills
  const catCounts = { all: periodDeals.length };
  for (const d of periodDeals) {
    if (state.flyerStoreFilter === "all" || d.store === state.flyerStoreFilter) {
      catCounts[d.category] = (catCounts[d.category] || 0) + 1;
    }
  }
  const filteredByStoreCount = state.flyerStoreFilter === "all" ? periodDeals.length : (storeCounts[state.flyerStoreFilter] || 0);

  $("categoryFilterPills").innerHTML = ["all", ...FLYER_CATEGORIES]
    .map((c) => {
      const label = c === "all" ? `All Categories (${filteredByStoreCount})` : `${c} (${catCounts[c] || 0})`;
      return `<button class="filter-pill ${state.flyerCategoryFilter === c ? "active" : ""}" data-cat="${escapeHtml(c)}">${escapeHtml(label)}</button>`;
    })
    .join("");

  $("categoryFilterPills").querySelectorAll(".filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.flyerCategoryFilter = btn.dataset.cat;
      renderFlyers();
    });
  });

  // Apply store, category & search filters
  let list = periodDeals.filter((d) => {
    if (state.flyerStoreFilter !== "all" && d.store !== state.flyerStoreFilter) return false;
    if (state.flyerCategoryFilter !== "all" && d.category !== state.flyerCategoryFilter) return false;
    if (state.flyerSearch) {
      const hay = `${d.name} ${d.brand || ""} ${d.category} ${d.store_label} ${(d.badges || []).join(" ")}`.toLowerCase();
      if (!hay.includes(state.flyerSearch.toLowerCase())) return false;
    }
    return true;
  });

  if (state.flyerSort === "discount") {
    list.sort((a, b) => (b.discount_pct || 0) - (a.discount_pct || 0) || (a.price || 999) - (b.price || 999));
  } else if (state.flyerSort === "price") {
    list.sort((a, b) => (a.price || 999) - (b.price || 999));
  } else if (state.flyerSort === "unit") {
    list.sort((a, b) => (a.unit_price || 999) - (b.unit_price || 999));
  } else if (state.flyerSort === "store") {
    list.sort((a, b) => a.store_label.localeCompare(b.store_label) || (a.price || 999) - (b.price || 999));
  }

  if (!list.length) {
    $("flyerGrid").innerHTML = `<div class="empty-state">No deals match your current date/store/category filters.</div>`;
    return;
  }

  $("flyerGrid").innerHTML = list
    .map((d) => {
      const badges = (d.badges || []).filter((b) => b !== "Sale").map(badgeHtml).join("");
      const dealBadge = d.deal_indicator ? `<span class="badge badge-deal">🔥 ${escapeHtml(d.deal_indicator)}</span>` : "";
      const upcomingBadge = d.is_upcoming ? `<span class="badge badge-upcoming">🔮 Preview</span>` : "";
      const dateStr = d.valid_from && d.valid_to ? `${formatShortDate(d.valid_from)} → ${formatShortDate(d.valid_to)}` : "";

      return `
      <article class="flyer-card">
        <div>
          ${d.image_url ? `<div class="flyer-img-wrap"><img src="${escapeHtml(d.image_url)}" alt="${escapeHtml(d.name)}" loading="lazy" /></div>` : ""}
          <div class="offer-meta" style="margin-top:8px">
            <span class="badge badge-store">${escapeHtml(d.store_label)}</span>
            <span class="badge badge-cat">${escapeHtml(d.category)}</span>
            ${upcomingBadge}
            ${badges}
            ${dealBadge}
          </div>
          <h3 class="flyer-card-title">${escapeHtml(d.name)}</h3>
          <div class="offer-price-row" style="margin-top:6px">
            <span class="offer-price">${d.price != null ? `$${d.price.toFixed(2)}` : "See flyer"}</span>
            ${d.original_price ? `<span class="offer-orig">$${d.original_price.toFixed(2)}</span>` : ""}
            ${d.discount_pct ? `<span class="badge badge-sale">-${d.discount_pct}%</span>` : ""}
          </div>
          ${d.unit_price_label ? `<div class="offer-unit">${escapeHtml(d.unit_price_label)}${d.size_text ? ` (${escapeHtml(d.size_text)})` : ""}</div>` : ""}
          ${dateStr ? `<div class="flyer-dates-tag">📅 ${escapeHtml(dateStr)}</div>` : ""}
        </div>
        <div class="flyer-card-actions">
          <a class="offer-link" href="${escapeHtml(d.url)}" target="_blank" rel="noopener">Store ↗</a>
          <button class="btn btn-outline btn-sm btn-add-deal" data-name="${escapeHtml(d.name)}" data-store="${escapeHtml(d.store_label)}" data-price="${d.price != null ? d.price.toFixed(2) : ""}">+ Add to List &amp; Keep</button>
        </div>
      </article>`;
    })
    .join("");

  $("flyerGrid").querySelectorAll(".btn-add-deal").forEach((btn) => {
    btn.addEventListener("click", () => addDealToListAndKeep(btn.dataset.name, btn.dataset.store, btn.dataset.price));
  });
}

async function addDealToListAndKeep(name, storeLabel, priceStr) {
  const cleanLine = priceStr ? `${name} (${storeLabel} $${priceStr})` : `${name} (${storeLabel})`;
  const ta = $("shoppingListInput");
  const lines = ta.value.split("\n").map((s) => s.trim()).filter(Boolean);
  if (!lines.some((l) => l.toLowerCase() === name.toLowerCase())) {
    lines.push(name);
    ta.value = lines.join("\n");
  }

  if (state.isStaticMode) {
    showToast(`Added '${name}' to list (local snapshot mode).`);
    return;
  }

  try {
    const res = await fetch("/api/keep/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item: cleanLine }),
    });
    const data = await res.json();
    if (data.ok) {
      showToast(`✅ Added to list & synced to Google Keep!`);
    } else {
      showToast(`Added to list locally (Keep: ${data.message})`);
    }
  } catch {
    showToast(`Added '${name}' to shopping list.`);
  }
}

// ---------------------------------------------------------------------------
// Event Wiring
// ---------------------------------------------------------------------------
function bindEvents() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`tab-${btn.dataset.tab}`).classList.add("active");
      if (btn.dataset.tab === "flyers" && state.flyerDeals.length === 0 && !state.isStaticMode) {
        loadFlyers();
      }
    });
  });

  $("postalSelect").addEventListener("change", () => {
    $("postalCustom").classList.toggle("hidden", $("postalSelect").value !== "CUSTOM");
  });

  $("lufaPupSelect").addEventListener("change", async () => {
    if (state.isStaticMode) return;
    const pup = $("lufaPupSelect").value;
    const res = await fetch(`/api/status?preferred_pup=${encodeURIComponent(pup)}`);
    if (res.ok) applyStatus(await res.json());
  });

  $("btnLoadKeep").addEventListener("click", loadFromKeep);
  $("btnCompare").addEventListener("click", runComparison);
  $("btnLoadFlyers").addEventListener("click", loadFlyers);
  $("btnPushKeep").addEventListener("click", pushSplitToKeep);
  $("btnCopySplit").addEventListener("click", copySplitLists);

  $("btnApplyTwoSplit").addEventListener("click", () => {
    const assign = state.split?.best_two_store_split?.assignments;
    if (!assign) return;
    state.selectedStores = { ...assign };
    renderComparison();
    showToast("Applied Best 2-Store Split!");
  });

  $("btnApplyAllSplit").addEventListener("click", () => {
    const assign = state.split?.best_all_store_split?.assignments;
    if (!assign) return;
    state.selectedStores = { ...assign };
    renderComparison();
    showToast("Applied Lowest-Per-Item Split!");
  });

  $("flyerDateSelect").addEventListener("change", (e) => {
    state.flyerDateFilter = e.target.value;
    if (state.flyerDateFilter !== "all") {
      state.flyerPeriodFilter = "all";
    }
    renderFlyers();
  });

  $("flyerSortSelect").addEventListener("change", (e) => {
    state.flyerSort = e.target.value;
    renderFlyers();
  });

  $("flyerSearchInput").addEventListener("input", (e) => {
    state.flyerSearch = e.target.value.trim();
    renderFlyers();
  });

  $("btnCloseSwap").addEventListener("click", closeSwapModal);
  $("swapModal").addEventListener("click", (e) => {
    if (e.target.id === "swapModal") closeSwapModal();
  });
  $("btnRunSwapSearch").addEventListener("click", runSingleStoreSearch);
  $("swapSearchInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") runSingleStoreSearch();
  });
}

document.addEventListener("DOMContentLoaded", initApp);
