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
  flyers: [],
  flyerDeals: [],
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
    .map((row) => {
      const bestStore = opt === "unit" ? row.best_store_by_unit : row.best_store_by_price;
      const selectedStore = state.selectedStores[row.query];

      const cells = STORES.map((storeId) => {
        const offer = row.offers[storeId];
        if (!offer || offer.price == null || offer.source === "search_link") {
          const url = offer?.url || "#";
          return `<td>
            <div class="search-link-cell">
              <div>No live match</div>
              <a class="offer-link" href="${escapeHtml(url)}" target="_blank" rel="noopener">Search ${STORE_LABELS[storeId]} ↗</a>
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
            <a class="offer-link" href="${escapeHtml(offer.url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">View on ${STORE_LABELS[storeId]} ↗</a>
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
}

function getSplitBuckets() {
  const buckets = {};
  for (const row of state.rows) {
    const s = state.selectedStores[row.query];
    if (!s) continue;
    const offer = row.offers[s];
    const line = offer && offer.price != null ? `${row.query} — ${offer.title} ($${offer.price.toFixed(2)})` : row.query;
    buckets[s] = buckets[s] || [];
    buckets[s].push(line);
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
    .map(([s, items]) => `🛒 ${STORE_LABELS[s] || s}\n` + items.map((i) => `- ${i}`).join("\n"))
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
  $("flyerGrid").innerHTML = `<div class="empty-state">Fetching weekly Quebec flyers for Avril, IGA, Provigo &amp; Maxi…</div>`;

  try {
    const pc = getActivePostalCode();
    const upcoming = $("chkUpcoming").checked;
    const res = await fetch(`/api/flyers?postal_code=${encodeURIComponent(pc)}&include_upcoming=${upcoming}`);
    const data = await res.json();
    state.flyers = data.flyers || [];
    state.flyerDeals = data.deals || [];
    $("flyerCountBadge").textContent = state.flyerDeals.length;
    renderFlyers();
    showToast(`Loaded ${state.flyerDeals.length} fresh produce & plant-based deals!`);
  } catch (err) {
    $("flyerGrid").innerHTML = `<div class="empty-state">Error loading flyers: ${escapeHtml(err.message)}</div>`;
  } finally {
    $("btnLoadFlyers").disabled = false;
  }
}

function renderFlyers() {
  // Dates summary
  if (state.flyers.length) {
    const summary = state.flyers
      .map((f) => `${f.store_label}: ${(f.valid_from || "").slice(0, 10)} → ${(f.valid_to || "").slice(0, 10)}${f.is_upcoming ? " (Next Week)" : ""}`)
      .join(" · ");
    $("flyerDatesSummary").textContent = summary;
  }

  // Store filter pills
  const storeCounts = { all: state.flyerDeals.length };
  for (const d of state.flyerDeals) storeCounts[d.store] = (storeCounts[d.store] || 0) + 1;

  $("storeFilterPills").innerHTML = ["all", "avril", "iga", "provigo", "maxi"]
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
  const catCounts = { all: state.flyerDeals.length };
  for (const d of state.flyerDeals) {
    if (state.flyerStoreFilter === "all" || d.store === state.flyerStoreFilter) {
      catCounts[d.category] = (catCounts[d.category] || 0) + 1;
    }
  }
  const filteredByStoreCount = state.flyerStoreFilter === "all" ? state.flyerDeals.length : (storeCounts[state.flyerStoreFilter] || 0);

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

  // Apply filters & sorting
  let list = state.flyerDeals.filter((d) => {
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
    $("flyerGrid").innerHTML = `<div class="empty-state">No deals match your current filters.</div>`;
    return;
  }

  $("flyerGrid").innerHTML = list
    .map((d) => {
      const badges = (d.badges || []).filter((b) => b !== "Sale").map(badgeHtml).join("");
      const dealBadge = d.deal_indicator ? `<span class="badge badge-deal">🔥 ${escapeHtml(d.deal_indicator)}</span>` : "";
      const upcomingBadge = d.is_upcoming ? `<span class="badge badge-upcoming">Next Week</span>` : "";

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

  $("flyerSortSelect").addEventListener("change", (e) => {
    state.flyerSort = e.target.value;
    renderFlyers();
  });

  $("flyerSearchInput").addEventListener("input", (e) => {
    state.flyerSearch = e.target.value.trim();
    renderFlyers();
  });
}

document.addEventListener("DOMContentLoaded", initApp);
