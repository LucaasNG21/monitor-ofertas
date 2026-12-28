(() => {
  const RUBROS = [
    { key: "Todos", label: "Todos", icon: "🌐" },
    { key: "Impresión 3D & Filamentos", label: "Impresión 3D & Filamentos", icon: "🖨️" },
    { key: "Máquinas de Coser", label: "Máquinas de Coser", icon: "🧵" },
    { key: "Tecnología & Electro", label: "Tecnología & Electro", icon: "💻" },
    { key: "Deportes & Fitness", label: "Deportes & Fitness", icon: "⚽" },
    { key: "Supermercados & Bebidas", label: "Supermercados & Bebidas", icon: "🛒" },
    { key: "Perfumería & Farmacia", label: "Perfumería & Farmacia", icon: "💄" },
    { key: "Hogar & Ropa Blanca", label: "Hogar & Ropa Blanca", icon: "🏠" },
    { key: "Moda & Calzado", label: "Moda & Calzado", icon: "👗" },
    { key: "Juguetes & Bebés", label: "Juguetes & Bebés", icon: "🧸" },
    { key: "Mascotas", label: "Mascotas", icon: "🐕" },
    { key: "Newsan", label: "Newsan", icon: "⚡" },
  ];

  const RUBRO_ICONS = Object.fromEntries(RUBROS.map((r) => [r.key, r.icon]));

  const state = {
    mode: "loading", // 'live' | 'static'
    snapshot: null,
    stores: [],
    radar: [],
    products: [],
    total: 0,
    offset: 0,
    limit: 60,
    view: "grid",
    alertsEnabled: localStorage.getItem("monitor_alerts") === "1",
    alertThreshold: Number(localStorage.getItem("monitor_threshold") || "50"),
    notifiedIds: new Set(),
    eventSource: null,
    filters: {
      rubro: "Todos",
      stores: [],
      sort: "recent",
      q: "",
      min_price: "",
      max_price: "",
      min_discount: 0,
      hours: "",
      validity: "active", // 'active' | 'all' | 'expired'
      size: "",
      only_promo: false,
      only_discount: false,
      include_out_of_stock: false,
      only_bugs: false,
      only_min: false,
      only_market_deal: false,
      only_hidden_deal: false,
      only_outlet: false,
    },
  };

  const $ = (id) => document.getElementById(id);

  function fmtARS(val) {
    const n = Math.round(Number(val) || 0);
    return "$ " + n.toLocaleString("es-AR");
  }

  function fmtDate(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      return d.toLocaleString("es-AR", {
        day: "2-digit",
        month: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
        hourCycle: "h23",
      });
    } catch {
      return iso;
    }
  }

  let lastPageRefreshAt = Date.now();

  function resetPageOpenTimer() {
    lastPageRefreshAt = Date.now();
    const el = $("pageOpenTimer");
    if (el) el.textContent = "0s";
  }

  function startPageOpenTimer() {
    const el = $("pageOpenTimer");
    if (!el) return;
    const render = () => {
      const totalSec = Math.max(0, Math.floor((Date.now() - lastPageRefreshAt) / 1000));
      let label = `${totalSec}s`;
      if (totalSec >= 3600) {
        const h = Math.floor(totalSec / 3600);
        const m = Math.floor((totalSec % 3600) / 60);
        const s = totalSec % 60;
        label = `${h}h ${String(m).padStart(2, "0")}m ${String(s).padStart(2, "0")}s`;
      } else if (totalSec >= 60) {
        const m = Math.floor(totalSec / 60);
        const s = totalSec % 60;
        label = `${m}m ${String(s).padStart(2, "0")}s`;
      }
      el.textContent = label;
    };
    render();
    setInterval(render, 1000);
    const box = $("pageOpenTimerBox");
    if (box) {
      box.addEventListener("click", () => {
        window.location.reload();
      });
    }
  }

  function fmtRelativeTime(iso) {
    if (!iso) return "";
    const ts = new Date(iso).getTime();
    if (!Number.isFinite(ts)) return "";
    const diffMin = Math.max(0, Math.round((Date.now() - ts) / 60000));
    if (diffMin < 2) return "recién";
    if (diffMin < 60) return `hace ${diffMin} min`;
    const diffH = Math.floor(diffMin / 60);
    if (diffH < 24) return `hace ${diffH} h`;
    const diffD = Math.floor(diffH / 24);
    return `hace ${diffD} d`;
  }

  function getOfferTimestamp(p) {
    const raw = p.offer_detected_at || p.updated_at || p.first_seen_at;
    const ts = raw ? new Date(raw).getTime() : 0;
    return Number.isFinite(ts) ? ts : 0;
  }

  function isProductVigente(p) {
    return Boolean(p.in_stock) && p.is_active !== false;
  }

  function escHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function safeUrl(url) {
    const s = String(url || "").trim();
    if (/^https?:\/\//i.test(s)) return s;
    return "#";
  }

  function showToast(msg) {
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    $("toastContainer").appendChild(el);
    setTimeout(() => el.remove(), 3600);
  }

  // Theme
  function initTheme() {
    const saved = localStorage.getItem("monitor_theme");
    if (saved === "dark") document.body.classList.add("dark");
    updateThemeBtn();
  }
  function updateThemeBtn() {
    const dark = document.body.classList.contains("dark");
    $("btnThemeToggle").textContent = dark ? "☀️ Modo Claro" : "🌙 Modo Oscuro";
  }

  // Detect live backend vs static JSON snapshot (also supports direct file:// opening)
  async function detectBackend() {
    if (window.location.protocol !== "file:") {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 2500);
      try {
        const res = await fetch("/api/health", { signal: controller.signal });
        clearTimeout(timer);
        if (res.ok) {
          const data = await res.json();
          if (data && data.mode === "live") {
            state.mode = "live";
            return;
          }
        }
      } catch {
        clearTimeout(timer);
      }
    }

    state.mode = "static";
    if (window.location.protocol !== "file:") {
      try {
        const snapRes = await fetch("./data/snapshot.json?v=" + Date.now(), { cache: "no-store" });
        if (snapRes.ok) {
          state.snapshot = await snapRes.json();
          return;
        }
      } catch {}
    }

    if (window.__INITIAL_SNAPSHOT__) {
      state.snapshot = window.__INITIAL_SNAPSHOT__;
      return;
    }
    throw new Error("No se pudieron cargar los datos iniciales.");
  }

  function applyModeUI() {
    const badge = $("modeBadge");
    if (state.mode === "live") {
      badge.className = "mode-badge mode-live";
      badge.textContent = "● En Vivo (Python)";
      $("btnQuickScan").classList.remove("hidden");
      $("btnScanAllFromModal").classList.remove("hidden");
      $("btnConsoleScan").classList.remove("hidden");
      connectSSE();
    } else {
      badge.className = "mode-badge mode-static";
      badge.textContent = "🟢 Catálogo Público";
      $("btnConsoleModal").classList.add("hidden");
      $("btnTestNotify").classList.add("hidden");
    }
  }

  // Data loaders
  async function loadSummaryAndMeta() {
    let summary, stores, radar;
    if (state.mode === "live") {
      [summary, stores, radar] = await Promise.all([
        fetch("/api/summary").then((r) => r.json()),
        fetch("/api/stores").then((r) => r.json()),
        fetch("/api/radar?limit=24").then((r) => r.json()),
      ]);
    } else {
      summary = state.snapshot.summary || {};
      stores = state.snapshot.stores || [];
      radar = state.snapshot.radar || [];
    }

    state.stores = stores;
    state.radar = radar;

    $("hdrStoreCount").textContent = summary.stores_count ?? stores.length;
    $("kpiProducts").textContent = (summary.total_products ?? 0).toLocaleString("es-AR");
    $("kpiBugs").textContent = (summary.bugs_count ?? 0).toLocaleString("es-AR");
    $("kpiMins").textContent = (summary.min_records_count ?? 0).toLocaleString("es-AR");
    const mktDeals =
      summary.market_deals_count ??
      (state.snapshot?.products || []).filter((p) => p.is_market_deal).length;
    const hidDeals =
      summary.hidden_deals_count ??
      (state.snapshot?.products || []).filter((p) => p.is_hidden_deal).length;
    if ($("kpiMarketDeals")) $("kpiMarketDeals").textContent = mktDeals.toLocaleString("es-AR");
    if ($("kpiMarketSub")) $("kpiMarketSub").textContent = `${hidDeals.toLocaleString("es-AR")} ocultas (sin baja publicada)`;
    $("kpiLastSync").textContent = fmtDate(summary.last_sync || state.snapshot?.generated_at);
    $("kpiSyncSub").textContent = summary.scanning
      ? "Escaneo en curso..."
      : state.mode === "live"
      ? "Actualización automática activa"
      : "Snapshot estático sincronizado";

    renderRadar();
    renderStorePicker();
    renderStoresMatrix();
    checkBrowserAlerts(radar);
  }

  function filterSnapshotProducts() {
    const f = state.filters;
    let list = [...(state.snapshot?.products || [])];
    if (f.validity === "active" && !f.include_out_of_stock) {
      list = list.filter((p) => isProductVigente(p));
    } else if (f.validity === "expired") {
      list = list.filter((p) => !isProductVigente(p));
    }
    if (f.rubro && f.rubro !== "Todos") list = list.filter((p) => p.rubro === f.rubro);
    if (f.stores.length) {
      const set = new Set(f.stores);
      list = list.filter((p) => set.has(p.store_id));
    }
    if (f.q.trim()) {
      const toks = f.q.trim().toLowerCase().split(/\s+/);
      list = list.filter((p) => {
        const hay = `${p.name} ${p.brand} ${p.store_name} ${p.promo_text || ""}`.toLowerCase();
        return toks.every((t) => hay.includes(t));
      });
    }
    if (f.min_price !== "") list = list.filter((p) => p.current_price >= Number(f.min_price));
    if (f.max_price !== "") list = list.filter((p) => p.current_price <= Number(f.max_price));
    if (f.min_discount > 0) {
      list = list.filter((p) => {
        const eff = Math.max(p.discount_pct || 0, p.is_market_deal ? p.market_discount_pct || 0 : 0);
        return eff >= Number(f.min_discount);
      });
    }
    if (f.hours !== "" && Number(f.hours) > 0) {
      const cutoff = Date.now() - Number(f.hours) * 3600 * 1000;
      list = list.filter((p) => getOfferTimestamp(p) >= cutoff);
    }
    if (f.size.trim()) {
      const sz = f.size.trim().toLowerCase();
      list = list.filter((p) => (p.sizes || []).some((s) => String(s).toLowerCase() === sz));
    }
    if (f.only_promo) list = list.filter((p) => Boolean(p.promo_text));
    if (f.only_discount) list = list.filter((p) => p.discount_pct >= 5 || p.is_market_deal);
    if (f.only_bugs) list = list.filter((p) => p.is_bug);
    if (f.only_min) list = list.filter((p) => p.is_min_record);
    if (f.only_market_deal) list = list.filter((p) => p.is_market_deal);
    if (f.only_hidden_deal) list = list.filter((p) => p.is_hidden_deal);
    if (f.only_outlet) {
      list = list.filter((p) => /outlet|usad|reacondicionad|caja abierta/i.test(`${p.promo_text || ""} ${p.name}`));
    }

    if (f.sort === "market_discount") {
      list.sort(
        (a, b) =>
          (b.is_market_deal ? 1 : 0) - (a.is_market_deal ? 1 : 0) ||
          (b.market_discount_pct || -999) - (a.market_discount_pct || -999) ||
          (b.market_peers_count || 0) - (a.market_peers_count || 0)
      );
    } else if (f.sort === "discount") {
      list.sort((a, b) => {
        const effB = Math.max(b.discount_pct || 0, b.is_market_deal ? b.market_discount_pct || 0 : 0);
        const effA = Math.max(a.discount_pct || 0, a.is_market_deal ? a.market_discount_pct || 0 : 0);
        return effB - effA || a.current_price - b.current_price;
      });
    } else if (f.sort === "drop_hist") {
      list.sort((a, b) => {
        const dropB = b.max_price > b.current_price ? ((b.max_price - b.current_price) / b.max_price) * 100 : 0;
        const dropA = a.max_price > a.current_price ? ((a.max_price - a.current_price) / a.max_price) * 100 : 0;
        return dropB - dropA || (b.history?.length || 0) - (a.history?.length || 0);
      });
    } else if (f.sort === "price_asc") {
      list.sort((a, b) => a.current_price - b.current_price);
    } else if (f.sort === "price_desc") {
      list.sort((a, b) => b.current_price - a.current_price);
    } else {
      list.sort((a, b) => getOfferTimestamp(b) - getOfferTimestamp(a) || b.discount_pct - a.discount_pct);
    }
    return list;
  }

  function buildQueryParams(extra = {}) {
    const f = state.filters;
    const params = new URLSearchParams();
    if (f.rubro && f.rubro !== "Todos") params.set("rubro", f.rubro);
    if (f.stores.length) params.set("stores", f.stores.join(","));
    if (f.q.trim()) params.set("q", f.q.trim());
    if (f.min_price !== "") params.set("min_price", f.min_price);
    if (f.max_price !== "") params.set("max_price", f.max_price);
    if (f.min_discount > 0) params.set("min_discount", f.min_discount);
    if (f.hours !== "") params.set("hours", f.hours);
    if (f.size.trim()) params.set("size", f.size.trim());
    if (f.only_promo) params.set("only_promo", "true");
    if (f.only_discount) params.set("only_discount", "true");
    if (f.include_out_of_stock) params.set("include_out_of_stock", "true");
    if (f.only_bugs) params.set("only_bugs", "true");
    if (f.only_min) params.set("only_min", "true");
    params.set("sort", f.sort);
    for (const [k, v] of Object.entries(extra)) params.set(k, String(v));
    return params;
  }

  async function loadProducts(append = false) {
    if (!append) state.offset = 0;

    let items = [];
    let total = 0;
    if (state.mode === "live") {
      const params = buildQueryParams({ limit: state.limit, offset: state.offset });
      const data = await fetch("/api/products?" + params.toString()).then((r) => r.json());
      items = data.items || [];
      total = data.total || 0;
    } else {
      const all = filterSnapshotProducts();
      total = all.length;
      items = all.slice(state.offset, state.offset + state.limit);
    }

    state.products = append ? state.products.concat(items) : items;
    state.total = total;
    state.offset = state.products.length;
    renderProducts();
  }

  // Renderers
  function renderRubros() {
    $("rubrosBar").innerHTML = RUBROS.map(
      (r) =>
        `<button type="button" class="rubro-pill ${
          state.filters.rubro === r.key ? "active" : ""
        }" data-rubro="${escHtml(r.key)}">${r.icon} ${escHtml(r.label)}</button>`
    ).join("");
  }

  function renderRadar() {
    const track = $("radarTrack");
    $("radarCount").textContent = state.radar.length;
    if (!state.radar.length) {
      track.innerHTML = `<div class="kpi-sub">Todavía no se detectaron bugs o récords recientes.</div>`;
      return;
    }
    track.innerHTML = state.radar
      .map((p) => {
        const icon = RUBRO_ICONS[p.rubro] || "🏷️";
        const tagClass = p.is_bug
          ? "tag-bug"
          : p.is_hidden_deal || p.is_market_deal
          ? "tag-market"
          : p.is_min_record
          ? "tag-min"
          : "tag-offer";
        const tagText = p.is_bug
          ? `🔥 Bug -${Math.round(p.discount_pct)}% · ${p.store_name}`
          : p.is_hidden_deal
          ? `🕵️ Oculta -${Math.round(p.market_discount_pct)}% vs mkt · ${p.store_name}`
          : p.is_market_deal
          ? `💎 -${Math.round(p.market_discount_pct)}% vs mkt · ${p.store_name}`
          : p.is_min_record
          ? `🏆 Mínimo -${Math.round(p.discount_pct)}% · ${p.store_name}`
          : `-${Math.round(p.discount_pct)}% · ${p.store_name}`;
        const thumb = p.image_url
          ? `<img class="radar-thumb" src="${escHtml(safeUrl(p.image_url))}" alt="" loading="lazy" onerror="this.outerHTML='<div class=radar-thumb>${icon}</div>'" />`
          : `<div class="radar-thumb">${icon}</div>`;
        return `
          <a class="radar-card" href="${escHtml(safeUrl(p.url))}" target="_blank" rel="noopener noreferrer">
            ${thumb}
            <div class="radar-info">
              <span class="radar-tag ${tagClass}">${escHtml(tagText)}</span>
              <div class="radar-name">${escHtml(p.name)}</div>
              <div class="radar-prices">
                <span class="price-now">${fmtARS(p.current_price)}</span>
                ${p.list_price > p.current_price ? `<span class="price-old">${fmtARS(p.list_price)}</span>` : ""}
              </div>
            </div>
          </a>`;
      })
      .join("");
  }

  function fmtHistoryDate(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      return d.toLocaleString("es-AR", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
        hourCycle: "h23",
      });
    } catch {
      return iso;
    }
  }

  function buildSparklineSvg(history) {
    if (!history || history.length < 2) return "";
    const vals = history.map((h) => Number(h.price) || 0);
    const min = Math.min(...vals);
    const max = Math.max(...vals);
    const span = max - min || 1;
    const w = 220, h = 34, pad = 5;
    let minPt = null, maxPt = null;
    const pts = vals
      .map((v, i) => {
        const x = pad + (i / (vals.length - 1)) * (w - pad * 2);
        const y = h - pad - ((v - min) / span) * (h - pad * 2);
        if (v === min && !minPt) minPt = { x, y };
        if (v === max && !maxPt) maxPt = { x, y };
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
    const dots = [
      maxPt ? `<circle cx="${maxPt.x.toFixed(1)}" cy="${maxPt.y.toFixed(1)}" r="3" fill="#f87171" />` : "",
      minPt ? `<circle cx="${minPt.x.toFixed(1)}" cy="${minPt.y.toFixed(1)}" r="3" fill="#22c55e" />` : "",
    ].join("");
    return `<svg width="100%" height="${h}" viewBox="0 0 ${w} ${h}" style="display:block;margin:2px 0 6px">
      <polyline fill="none" stroke="#38bdf8" stroke-width="2" stroke-linejoin="round" points="${pts}" />
      ${dots}
    </svg>`;
  }

  function buildHistoryEntriesHtml(p, maxRows = 6) {
    let raw = Array.isArray(p.history) ? p.history.filter((h) => Number(h.price) > 0) : [];
    if (!raw.length) {
      raw = [{ price: p.current_price, date: p.updated_at || p.first_seen_at }];
    }
    const vals = raw.map((h) => Number(h.price));
    const minV = Math.min(...vals, Number(p.min_price) || Infinity);
    const maxV = Math.max(...vals, Number(p.max_price) || 0);

    // Build chronologically so each point knows delta vs previous point, then display newest first ("Recientes primero")
    const enriched = raw.map((h, idx) => {
      const price = Number(h.price);
      const prevPrice = idx > 0 ? Number(raw[idx - 1].price) : null;
      let deltaHtml = "";
      const isMinPeak = raw.length >= 2 && price <= minV + 1 && minV < maxV;
      const isMaxPeak = raw.length >= 2 && price >= maxV - 1 && maxV > minV;

      if (prevPrice !== null && prevPrice > 0) {
        const diff = price - prevPrice;
        const pct = Math.round((Math.abs(diff) / prevPrice) * 100);
        if (diff < -1 && pct >= 1) {
          deltaHtml = `<div class="hist-delta is-drop">Descuento: ${pct}% OFF${isMinPeak ? " · 🏆 Mínimo" : ""}</div>`;
        } else if (diff > 1 && pct >= 1) {
          deltaHtml = `<div class="hist-delta is-rise">Aumento: +${pct}%${isMaxPeak ? " · 🔺 Pico máx." : ""}</div>`;
        }
      } else if (raw.length === 1) {
        deltaHtml = `<div class="hist-delta is-init">Seguimiento iniciado · Próximos cambios aparecerán acá</div>`;
      } else if (isMaxPeak) {
        deltaHtml = `<div class="hist-delta is-init">🔺 Pico máximo inicial</div>`;
      }
      return { price, date: h.date, deltaHtml };
    });

    const shown = enriched.slice(-maxRows).reverse();
    const rowsHtml = shown
      .map(
        (e) => `
        <div class="hist-entry">
          <div class="hist-entry-top">
            <span class="hist-entry-price">${fmtARS(e.price)}</span>
            <span class="hist-entry-date">${escHtml(fmtHistoryDate(e.date))}</span>
          </div>
          ${e.deltaHtml}
        </div>`
      )
      .join("");

    const firstDateStr = raw.length && raw[0].date ? fmtDate(raw[0].date).split(",")[0] : "";
    const peaksHtml =
      maxV > minV || firstDateStr
        ? `<div class="hist-peaks-bar">
             ${maxV > minV ? `<span class="hist-peak-min">🏆 Mín: ${fmtARS(minV)}</span><span class="hist-peak-max">🔺 Máx: ${fmtARS(maxV)}</span>` : ""}
             ${firstDateStr ? `<span style="color:#94a3b8">📅 Desde ${escHtml(firstDateStr)}</span>` : ""}
           </div>`
        : "";

    return { raw, peaksHtml, rowsHtml };
  }

  function renderProducts() {
    const container = $("productsContainer");
    container.className = state.view === "list" ? "products-list" : "products-grid";
    $("resultsCount").textContent = `${state.total.toLocaleString("es-AR")} resultado(s)`;

    if (!state.products.length) {
      container.innerHTML = `<div class="empty-state">
        <h3>No se encontraron productos con estos filtros (≥ ${state.filters.min_discount}% OFF)</h3>
        <p>En tiendas chicas (como Impresión 3D) las ofertas reales suelen aparecer entre 20% y 50% OFF.</p>
        ${
          state.filters.min_discount > 0
            ? `<button id="btnShowAllDiscounts" class="pill-btn pill-primary" type="button" style="margin-top:10px">Ver todos los descuentos en este rubro</button>`
            : ""
        }
      </div>`;
      const showAllBtn = $("btnShowAllDiscounts");
      if (showAllBtn) {
        showAllBtn.addEventListener("click", () => {
          state.filters.min_discount = 0;
          $("selMinDiscount").value = "0";
          loadProducts(false);
        });
      }
      $("btnLoadMore").classList.add("hidden");
      return;
    }

    container.innerHTML = state.products
      .map((p) => {
        const icon = RUBRO_ICONS[p.rubro] || "🏷️";
        const disc = Math.round(p.discount_pct || 0);
        const media = p.image_url
          ? `<img src="${escHtml(safeUrl(p.image_url))}" alt="${escHtml(p.name)}" loading="lazy" onerror="this.outerHTML='<div class=img-placeholder><span>${icon}</span><small>${escHtml(p.store_name)}</small></div>'" />`
          : `<div class="img-placeholder"><span>${icon}</span><small>${escHtml(p.store_name)}</small></div>`;

        const { raw: hist, peaksHtml, rowsHtml } = buildHistoryEntriesHtml(p, 6);
        const historyPopoverHtml = `
          <div class="history-popover">
            <div class="hist-pop-header">
              <span class="hist-pop-title">📈 Historial de Precios</span>
              <span class="hist-pop-sub">Recientes primero</span>
            </div>
            ${peaksHtml}
            ${buildSparklineSvg(hist)}
            ${rowsHtml}
          </div>`;

        const sizesHtml =
          p.sizes && p.sizes.length
            ? `<div class="sizes-row"><span class="kpi-sub">Talles:</span>${p.sizes
                .slice(0, 6)
                .map((s) => `<span class="size-chip">${escHtml(s)}</span>`)
                .join("")}</div>`
            : "";

        const mktPrice = Number(p.market_price || 0);
        const mktDisc = Number(p.market_discount_pct || 0);
        const mktPeers = Number(p.market_peers_count || 0);
        let marketBoxHtml = "";
        if (mktPrice > 0 && mktPeers > 0) {
          const webLbl = `${mktPeers} ${mktPeers === 1 ? "web" : "webs"}${p.market_match_type === "ean" ? " · EAN" : ""}`;
          if (mktDisc >= 5) {
            const savings = Math.max(0, mktPrice - p.current_price);
            marketBoxHtml = `<div class="market-compare-box is-cheaper">⚖️ Mercado (${webLbl}): <strong>${fmtARS(
              mktPrice
            )}</strong> · <strong>-${Math.round(mktDisc)}%</strong> (ahorrás ${fmtARS(savings)})</div>`;
          } else if (mktDisc <= -10) {
            marketBoxHtml = `<div class="market-compare-box is-pricier">⚠️ Más barato en otra web: <strong>${fmtARS(
              p.market_min_price || mktPrice
            )}</strong> (+${Math.round(Math.abs(mktDisc))}% vs mercado)</div>`;
          }
        }

        const vigente = isProductVigente(p);
        const detIso = p.offer_detected_at || p.updated_at || p.first_seen_at;
        const detRel = fmtRelativeTime(detIso);
        const verifTxt = fmtDate(p.updated_at || detIso);
        const validityHtml = vigente
          ? `<div class="validity-line is-vigente"><span>🟢 Vigente · ${escHtml(detRel || "activa")}</span><span>${escHtml(verifTxt)}</span></div>`
          : `<div class="validity-line is-vencida"><span>🔴 No vigente / Sin stock</span><span>Últ. ${escHtml(verifTxt)}</span></div>`;

        return `
          <article class="product-card ${vigente ? "" : "out-of-stock"}">
            <div class="card-media">
              ${media}
              ${
                disc >= 5
                  ? `<span class="badge-discount ${p.is_bug ? "is-bug" : ""}">-${disc}%</span>`
                  : p.is_market_deal
                  ? `<span class="badge-discount" style="background:var(--purple)">💎 -${Math.round(mktDisc)}% mkt</span>`
                  : ""
              }
              <div class="badge-flags">
                ${p.is_bug ? `<span class="flag-pill flag-bug">🔥 BUG</span>` : ""}
                ${p.is_hidden_deal ? `<span class="flag-pill flag-hidden">🕵️ OCULTA</span>` : ""}
                ${p.is_market_deal ? `<span class="flag-pill flag-market">💎 -${Math.round(mktDisc)}% MKT</span>` : ""}
                ${p.is_min_record ? `<span class="flag-pill flag-min">🏆 MÍNIMO</span>` : ""}
                ${!vigente ? `<span class="flag-pill flag-oos">NO VIGENTE</span>` : ""}
              </div>
            </div>
            <div class="card-body">
              <div class="card-store-row">
                <span class="store-chip">${escHtml(p.store_name)}</span>
                <span>${escHtml(p.brand && p.brand !== p.store_name ? p.brand : p.rubro)}</span>
              </div>
              <h3 class="card-title" title="${escHtml(p.name)}">${escHtml(p.name)}</h3>
              <div class="price-block">
                <span class="card-price">${fmtARS(p.current_price)}</span>
                ${
                  p.list_price > p.current_price
                    ? `<span class="card-old-price">Antes: ${fmtARS(p.list_price)}</span>`
                    : ""
                }
                <span class="history-hint">📈 Historial</span>
              </div>
              ${validityHtml}
              ${marketBoxHtml}
              ${sizesHtml}
              ${p.promo_text ? `<div class="promo-line">✨ ${escHtml(p.promo_text)}</div>` : ""}
            </div>
            ${historyPopoverHtml}
            <div class="card-actions">
              <button class="card-btn" type="button" data-action="detail" data-id="${escHtml(p.id)}">👁️ Ver</button>
              <a class="card-btn card-btn-go" href="${escHtml(safeUrl(p.url))}" target="_blank" rel="noopener noreferrer">IR ↗</a>
              <button class="card-btn" type="button" data-action="compare" data-id="${escHtml(p.id)}">🔍 Comparar</button>
              <button class="card-btn" type="button" data-action="copy" data-id="${escHtml(p.id)}">📋 Copiar</button>
            </div>
          </article>`;
      })
      .join("");

    $("btnLoadMore").classList.toggle("hidden", state.products.length >= state.total);
  }

  function renderStorePicker(filterTxt = "") {
    const q = filterTxt.trim().toLowerCase();
    const list = state.stores.filter(
      (s) => !q || s.name.toLowerCase().includes(q) || s.rubro.toLowerCase().includes(q)
    );
    const selected = new Set(state.filters.stores);
    $("storePickerList").innerHTML = list
      .map(
        (s) => `
        <label class="store-option">
          <input type="checkbox" value="${escHtml(s.store_id)}" ${selected.has(s.store_id) ? "checked" : ""} />
          <span>${escHtml(s.name)}</span>
        </label>`
      )
      .join("");
    $("storePickerLabel").textContent =
      state.filters.stores.length === 0
        ? "Todas las tiendas"
        : `${state.filters.stores.length} tienda(s) seleccionada(s)`;
  }

  function renderStoresMatrix(filterTxt = "") {
    const q = filterTxt.trim().toLowerCase();
    const rows = state.stores.filter(
      (s) =>
        !q ||
        s.name.toLowerCase().includes(q) ||
        s.domain.toLowerCase().includes(q) ||
        s.rubro.toLowerCase().includes(q)
    );
    const okCnt = state.stores.filter((s) => s.status === "ok").length;
    const warnCnt = state.stores.filter((s) => ["rate_limited", "blocked", "warning"].includes(s.status)).length;
    const errCnt = state.stores.filter((s) => s.status === "error").length;

    $("matrixStats").innerHTML = `
      <span class="st-pill st-ok">OK: ${okCnt}</span>
      <span class="st-pill st-warning">Aviso/Limit: ${warnCnt}</span>
      <span class="st-pill st-error">Error: ${errCnt}</span>
    `;

    $("storesMatrixBody").innerHTML = rows
      .map(
        (s) => `
        <tr>
          <td><strong>${escHtml(s.name)}</strong><br/><span class="kpi-sub">${escHtml(s.domain)}</span></td>
          <td>${escHtml(s.rubro)}</td>
          <td><code>${escHtml((s.platform || "vtex").toUpperCase())}</code></td>
          <td><span class="st-pill st-${escHtml(s.status || "idle")}" title="${escHtml(s.last_error || "")}">${escHtml(
          s.status || "idle"
        )}</span></td>
          <td>${s.products_count ?? 0}</td>
          <td>${s.offers_count ?? 0}</td>
          <td>${s.bugs_count ? `🔥 ${s.bugs_count}` : 0}</td>
          <td>${s.duration_sec ? s.duration_sec + "s" : "—"}</td>
          <td>${fmtDate(s.last_scan)}</td>
          <td>${
            state.mode === "live"
              ? `<button class="pill-btn pill-sm" type="button" data-rescan="${escHtml(s.store_id)}">🔄</button>`
              : `<span class="kpi-sub">Estático</span>`
          }</td>
        </tr>`
      )
      .join("");
  }

  // Modals: Detail & Compare
  function openDetailModal(productId) {
    const p = state.products.find((x) => x.id === productId) || state.radar.find((x) => x.id === productId);
    if (!p) return;
    $("detailTitle").textContent = p.name;
    const hist = p.history || [];
    $("detailBody").innerHTML = `
      <div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap">
        ${
          p.image_url
            ? `<img src="${escHtml(p.image_url)}" style="width:110px;height:110px;object-fit:contain;background:#fff;border-radius:10px;padding:6px;border:1px solid var(--border)" />`
            : ""
        }
        <div>
          <div class="store-chip" style="display:inline-block;margin-bottom:6px">${escHtml(p.store_name)} · ${escHtml(
      p.rubro
    )}</div>
          <div class="card-price">${fmtARS(p.current_price)} ${
      p.list_price > p.current_price ? `<span class="card-old-price">${fmtARS(p.list_price)}</span>` : ""
    }</div>
          <div class="kpi-sub">Mínimo registrado: <strong>${fmtARS(p.min_price)}</strong> · Máximo: <strong>${fmtARS(
      p.max_price
    )}</strong></div>
          <div class="kpi-sub">Descuento: <strong>-${Math.round(p.discount_pct)}%</strong> · Actualizado: ${fmtDate(
      p.updated_at
    )}</div>
        </div>
      </div>
      <div style="background:rgba(18,20,26,0.95);color:#f8fafc;border-radius:12px;padding:12px 14px">
        <div class="hist-pop-header">
          <span class="hist-pop-title">📈 Historial de Precios (Picos y Evolución)</span>
          <span class="hist-pop-sub">Recientes primero</span>
        </div>
        ${(() => {
          const dHist = buildHistoryEntriesHtml(p, 25);
          return `${dHist.peaksHtml}${buildSparklineSvg(dHist.raw)}${dHist.rowsHtml}`;
        })()}
      </div>
      <div style="display:flex;gap:8px;justify-content:flex-end">
        <a class="pill-btn pill-primary" href="${escHtml(safeUrl(p.url))}" target="_blank" rel="noopener noreferrer">Abrir en ${escHtml(
      p.store_name
    )} ↗</a>
      </div>
    `;
    $("modalDetail").classList.remove("hidden");
  }

  async function openCompareModal(productId) {
    const p = state.products.find((x) => x.id === productId);
    if (!p) return;
    $("compareSubtitle").textContent = `${p.store_name}: ${p.name} — ${fmtARS(p.current_price)}`;
    $("compareBody").innerHTML = `<p class="kpi-sub">Buscando en otras tiendas...</p>`;
    $("modalCompare").classList.remove("hidden");

    const verifiedPeers = Array.isArray(p.market_peers) ? p.market_peers : [];
    const seenUrls = new Set(verifiedPeers.map((x) => x.url));

    let matches = [];
    if (state.mode === "live") {
      const res = await fetch(
        `/api/compare?q=${encodeURIComponent(p.name)}&exclude_id=${encodeURIComponent(p.id)}`
      ).then((r) => r.json());
      matches = (res.matches || []).filter((m) => !seenUrls.has(m.url));
    } else {
      const stop = new Set(["de", "la", "el", "los", "las", "con", "para", "por", "sin", "en", "y"]);
      const toks = p.name
        .toLowerCase()
        .split(/[^0-9a-záéíóúñ]+/)
        .filter((t) => t.length >= 3 && !stop.has(t))
        .slice(0, 4);
      matches = (state.snapshot?.products || [])
        .filter(
          (x) =>
            x.id !== p.id &&
            x.rubro === p.rubro &&
            !seenUrls.has(x.url) &&
            toks.filter((t) => x.name.toLowerCase().includes(t)).length >= Math.min(2, toks.length)
        )
        .sort((a, b) => a.current_price - b.current_price)
        .slice(0, 12);
    }

    if (!verifiedPeers.length && !matches.length) {
      $("compareBody").innerHTML = `<p class="kpi-sub">No se encontraron coincidencias similares en otras tiendas todavía.</p>`;
      return;
    }

    let html = "";
    if (verifiedPeers.length) {
      const mktSummary = p.market_price
        ? `<div class="market-compare-box ${p.market_discount_pct >= 0 ? "is-cheaper" : "is-pricier"}">
            Precio de referencia en otras webs: <strong>${fmtARS(p.market_price)}</strong>
            (${p.market_discount_pct >= 0 ? `esta tienda está <strong>-${Math.round(p.market_discount_pct)}% más barata</strong>` : `esta tienda está <strong>+${Math.round(Math.abs(p.market_discount_pct))}% más cara</strong>`})
          </div>`
        : "";
      html += mktSummary;
      html += `<div class="compare-section-title">⚖️ Mismo producto verificado en otras webs (${verifiedPeers.length})</div>`;
      html += verifiedPeers
        .map((m) => {
          const diff = Number(m.diff_pct || 0);
          const diffTag =
            diff > 0
              ? `<span class="diff-tag diff-more">+${Math.round(diff)}% más caro allá</span>`
              : diff < 0
              ? `<span class="diff-tag diff-less">${Math.round(diff)}% más barato allá</span>`
              : `<span class="diff-tag">Igual precio</span>`;
          const mBadge = m.match_type === "ean" ? "✅ EAN exacto" : "🎯 Coincidencia exacta";
          return `
          <div class="compare-item is-verified">
            <div>
              <strong>${escHtml(m.store_name)}</strong> <span class="kpi-sub">(${mBadge})</span><br/>
              <span class="kpi-sub">${escHtml(m.name)}</span>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;flex-wrap:wrap;justify-content:flex-end">
              ${diffTag}
              <strong class="price-now">${fmtARS(m.price)}</strong>
              <a class="pill-btn pill-sm" href="${escHtml(safeUrl(m.url))}" target="_blank" rel="noopener noreferrer">IR ↗</a>
            </div>
          </div>`;
        })
        .join("");
    }

    if (matches.length) {
      html += `<div class="compare-section-title">🔎 Otros productos similares en el mismo rubro</div>`;
      html += matches
        .map(
          (m) => `
          <div class="compare-item">
            <div>
              <strong>${escHtml(m.store_name)}</strong> · <span class="kpi-sub">${escHtml(m.name)}</span>
            </div>
            <div style="display:flex;align-items:center;gap:10px;flex-shrink:0">
              <strong class="price-now">${fmtARS(m.current_price)}</strong>
              <a class="pill-btn pill-sm" href="${escHtml(safeUrl(m.url))}" target="_blank" rel="noopener noreferrer">IR ↗</a>
            </div>
          </div>`
        )
        .join("");
    }

    $("compareBody").innerHTML = html;
  }

  // Copy offer text
  async function copyOffer(productId) {
    const p = state.products.find((x) => x.id === productId);
    if (!p) return;
    const prefix = p.is_bug ? "🔥 POSIBLE BUG" : p.is_min_record ? "🏆 MÍNIMO HISTÓRICO" : "🏷️ OFERTA";
    const text = `${prefix} (-${Math.round(p.discount_pct)}%)\n${p.name}\n🏪 ${p.store_name}\n💰 ${fmtARS(
      p.current_price
    )}${p.list_price > p.current_price ? ` (Antes: ${fmtARS(p.list_price)})` : ""}\n🔗 ${p.url}`;
    try {
      await navigator.clipboard.writeText(text);
      showToast("Oferta copiada al portapapeles 📋");
    } catch {
      showToast("No se pudo copiar automáticamente.");
    }
  }

  // CSV Export
  function exportCsv() {
    if (state.mode === "live") {
      const params = buildQueryParams();
      window.location.href = "/api/export.csv?" + params.toString();
      return;
    }
    const items = filterSnapshotProducts();
    const header = [
      "Tienda",
      "Rubro",
      "Producto",
      "Precio Actual",
      "Precio Lista",
      "Descuento Tienda %",
      "Precio Mercado",
      "% vs Mercado",
      "Oferta Oculta",
      "Webs Comparadas",
      "Bug",
      "URL",
    ];
    const lines = [header.join(",")].concat(
      items.map((p) =>
        [
          p.store_name,
          p.rubro,
          p.name,
          p.current_price,
          p.list_price,
          p.discount_pct,
          p.market_price || "",
          p.market_discount_pct || 0,
          p.is_hidden_deal ? "SI" : "NO",
          p.market_peers_count || 0,
          p.is_bug ? "SI" : "NO",
          p.url,
        ]
          .map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`)
          .join(",")
      )
    );
    const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "ofertas_monitor.csv";
    a.click();
    showToast(`Exportados ${items.length} productos a CSV 📥`);
  }

  // Live SSE Console
  function appendConsoleLine(entry) {
    const out = $("consoleOutput");
    const div = document.createElement("div");
    div.className = "log-line";
    const lvlClass = `log-${entry.level || "info"}`;
    div.innerHTML = `<span class="log-ts">[${escHtml(entry.ts)}]</span> <span class="log-store">[${escHtml(
      entry.store_id || "sys"
    )}]</span> <span class="${lvlClass}">${escHtml(entry.message)}</span>`;
    out.appendChild(div);
    while (out.children.length > 350) out.removeChild(out.firstChild);
    out.scrollTop = out.scrollHeight;
  }

  function connectSSE() {
    if (state.eventSource) state.eventSource.close();
    const es = new EventSource("/api/events");
    es.onmessage = (ev) => {
      try {
        const entry = JSON.parse(ev.data);
        appendConsoleLine(entry);
        if (entry.store_id === "sys" && String(entry.message || "").includes("Ciclo completo")) {
          loadSummaryAndMeta();
          loadProducts(false);
        }
      } catch {}
    };
    state.eventSource = es;
  }

  async function triggerScan(storeId = null) {
    if (state.mode !== "live") {
      showToast("En modo estático los escaneos corren desde GitHub Actions o el bot Python.");
      return;
    }
    const url = storeId ? `/api/scan/${encodeURIComponent(storeId)}` : "/api/scan";
    const res = await fetch(url, { method: "POST" }).then((r) => r.json());
    showToast(res.message || "Escaneo iniciado");
    if (res.started) $("modalConsole").classList.remove("hidden");
  }

  // Browser & Telegram Alerts
  function updateAlertBtn() {
    const btn = $("btnToggleAlerts");
    btn.textContent = state.alertsEnabled ? "🔔 Alertas Activas" : "🔕 Activar Alertas";
    btn.classList.toggle("active", state.alertsEnabled);
    $("selAlertThreshold").value = String(state.alertThreshold);
  }

  function checkBrowserAlerts(items) {
    if (!state.alertsEnabled || !("Notification" in window) || Notification.permission !== "granted") return;
    for (const p of items) {
      if (state.notifiedIds.has(p.id)) continue;
      if (p.discount_pct >= state.alertThreshold || p.is_bug) {
        state.notifiedIds.add(p.id);
        new Notification(`${p.is_bug ? "🔥 BUG" : "🏷️ OFERTA"} -${Math.round(p.discount_pct)}% en ${p.store_name}`, {
          body: `${p.name} — ${fmtARS(p.current_price)}`,
        });
      }
    }
  }

  async function testNotifications() {
    if ("Notification" in window) {
      const perm = Notification.permission === "granted" ? "granted" : await Notification.requestPermission();
      if (perm === "granted") {
        new Notification("✅ Monitor de Ofertas y Precios", {
          body: "Las notificaciones del navegador están funcionando correctamente.",
        });
      }
    }
    if (state.mode === "live") {
      const res = await fetch("/api/test-telegram", { method: "POST" }).then((r) => r.json());
      showToast(res.message);
    } else {
      showToast("Notificación de prueba disparada en el navegador 📲");
    }
  }

  // Event bindings
  function bindEvents() {
    $("btnThemeToggle").addEventListener("click", () => {
      document.body.classList.toggle("dark");
      localStorage.setItem("monitor_theme", document.body.classList.contains("dark") ? "dark" : "light");
      updateThemeBtn();
    });

    $("btnStoresModal").addEventListener("click", () => $("modalStores").classList.remove("hidden"));
    $("btnConsoleModal").addEventListener("click", () => $("modalConsole").classList.remove("hidden"));
    $("btnExportCsv").addEventListener("click", exportCsv);
    $("btnQuickScan").addEventListener("click", () => triggerScan());
    $("btnScanAllFromModal").addEventListener("click", () => triggerScan());
    $("btnConsoleScan").addEventListener("click", () => triggerScan());
    $("btnConsoleClear").addEventListener("click", () => ($("consoleOutput").innerHTML = ""));
    $("btnTestNotify").addEventListener("click", testNotifications);

    $("btnToggleAlerts").addEventListener("click", async () => {
      if (!state.alertsEnabled && "Notification" in window && Notification.permission !== "granted") {
        const perm = await Notification.requestPermission();
        if (perm !== "granted") {
          showToast("Habilitá los permisos de notificación en tu navegador.");
          return;
        }
      }
      state.alertsEnabled = !state.alertsEnabled;
      localStorage.setItem("monitor_alerts", state.alertsEnabled ? "1" : "0");
      updateAlertBtn();
      showToast(state.alertsEnabled ? "Alertas activadas 🔔" : "Alertas silenciadas 🔕");
    });

    $("selAlertThreshold").addEventListener("change", (e) => {
      state.alertThreshold = Number(e.target.value);
      localStorage.setItem("monitor_threshold", String(state.alertThreshold));
    });

    // KPI quick filters
    $("kpiBugBtn").addEventListener("click", () => {
      state.filters.only_bugs = !state.filters.only_bugs;
      $("chkBug").checked = state.filters.only_bugs;
      loadProducts(false);
    });
    $("kpiMinBtn").addEventListener("click", () => {
      state.filters.only_min = !state.filters.only_min;
      $("chkMin").checked = state.filters.only_min;
      loadProducts(false);
    });
    if ($("kpiMarketBtn")) {
      $("kpiMarketBtn").addEventListener("click", () => {
        state.filters.only_market_deal = !state.filters.only_market_deal;
        $("chkMarketDeal").checked = state.filters.only_market_deal;
        if (state.filters.only_market_deal) {
          state.filters.min_discount = 0;
          $("selMinDiscount").value = "0";
          state.filters.sort = "market_discount";
          $("selSort").value = "market_discount";
          if ($("btnSortMaxDiscount")) $("btnSortMaxDiscount").classList.remove("active");
        }
        loadProducts(false);
      });
    }

    // Radar controls
    $("radarPrev").addEventListener("click", () => ($("radarTrack").scrollLeft -= 300));
    $("radarNext").addEventListener("click", () => ($("radarTrack").scrollLeft += 300));
    $("radarCollapse").addEventListener("click", () => {
      const hidden = $("radarTrack").classList.toggle("hidden");
      $("radarCollapse").textContent = hidden ? "Mostrar" : "Ocultar";
    });

    // Rubros
    $("rubrosBar").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-rubro]");
      if (!btn) return;
      state.filters.rubro = btn.dataset.rubro;
      renderRubros();
      loadProducts(false);
    });

    // Store picker dropdown
    $("btnStorePicker").addEventListener("click", () => $("storePickerMenu").classList.toggle("hidden"));
    document.addEventListener("click", (e) => {
      if (!e.target.closest("#storeDropdown")) $("storePickerMenu").classList.add("hidden");
    });
    $("storePickerSearch").addEventListener("input", (e) => renderStorePicker(e.target.value));
    $("storePickerList").addEventListener("change", (e) => {
      if (e.target.type !== "checkbox") return;
      const val = e.target.value;
      const set = new Set(state.filters.stores);
      if (e.target.checked) set.add(val);
      else set.delete(val);
      state.filters.stores = Array.from(set);
      renderStorePicker($("storePickerSearch").value);
      loadProducts(false);
    });
    $("btnStoresAll").addEventListener("click", () => {
      state.filters.stores = [];
      renderStorePicker($("storePickerSearch").value);
      loadProducts(false);
    });
    $("btnStoresNone").addEventListener("click", () => {
      state.filters.stores = [];
      renderStorePicker($("storePickerSearch").value);
      loadProducts(false);
    });

    // Inputs & checkboxes
    let searchTimer = null;
    const debouncedLoad = () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadProducts(false), 260);
    };

    const syncSortUI = () => {
      if ($("btnSortMaxDiscount")) {
        $("btnSortMaxDiscount").classList.toggle("active", state.filters.sort === "discount");
      }
      $("selSort").value = state.filters.sort;
    };

    const syncTimeUI = () => {
      const hStr = String(state.filters.hours || "");
      let matchedPreset = false;
      document.querySelectorAll("#timeQuickBar [data-hours]").forEach((btn) => {
        const isMatch = btn.dataset.hours === hStr;
        if (isMatch && hStr !== "") matchedPreset = true;
        btn.classList.toggle("active", isMatch);
      });
      if ($("inpCustomHours")) {
        $("inpCustomHours").classList.toggle("active", hStr !== "" && !matchedPreset);
      }
    };

    if ($("btnSortMaxDiscount")) {
      $("btnSortMaxDiscount").addEventListener("click", () => {
        state.filters.sort = state.filters.sort === "discount" ? "recent" : "discount";
        syncSortUI();
        loadProducts(false);
        showToast(
          state.filters.sort === "discount"
            ? "Ordenado por 🔥 Máximo Descuento"
            : "Ordenado por más recientes"
        );
      });
    }

    $("selSort").addEventListener("change", (e) => {
      state.filters.sort = e.target.value;
      syncSortUI();
      loadProducts(false);
    });
    $("inpSearch").addEventListener("input", (e) => {
      state.filters.q = e.target.value;
      debouncedLoad();
    });
    $("inpMinPrice").addEventListener("input", (e) => {
      state.filters.min_price = e.target.value;
      debouncedLoad();
    });
    $("inpMaxPrice").addEventListener("input", (e) => {
      state.filters.max_price = e.target.value;
      debouncedLoad();
    });
    $("selMinDiscount").addEventListener("change", (e) => {
      state.filters.min_discount = Number(e.target.value) || 0;
      loadProducts(false);
    });

    if ($("timeQuickBar")) {
      $("timeQuickBar").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-hours]");
        if (!btn) return;
        state.filters.hours = btn.dataset.hours;
        if ($("inpCustomHours")) $("inpCustomHours").value = btn.dataset.hours;
        syncTimeUI();
        loadProducts(false);
      });
    }
    if ($("inpCustomHours")) {
      $("inpCustomHours").addEventListener("input", (e) => {
        const raw = e.target.value.trim();
        const num = Number(raw);
        state.filters.hours = raw && Number.isFinite(num) && num > 0 ? String(num) : "";
        syncTimeUI();
        debouncedLoad();
      });
    }
    if ($("selValidity")) {
      $("selValidity").addEventListener("change", (e) => {
        state.filters.validity = e.target.value;
        state.filters.include_out_of_stock = e.target.value !== "active";
        $("chkOutOfStock").checked = state.filters.include_out_of_stock;
        loadProducts(false);
      });
    }
    $("inpSize").addEventListener("input", (e) => {
      state.filters.size = e.target.value;
      debouncedLoad();
    });

    const chkMap = [
      ["chkPromo", "only_promo"],
      ["chkDiscount", "only_discount"],
      ["chkOutOfStock", "include_out_of_stock"],
      ["chkBug", "only_bugs"],
      ["chkMin", "only_min"],
      ["chkMarketDeal", "only_market_deal"],
      ["chkHiddenDeal", "only_hidden_deal"],
      ["chkOutlet", "only_outlet"],
    ];
    for (const [elId, key] of chkMap) {
      $(elId).addEventListener("change", (e) => {
        state.filters[key] = e.target.checked;
        if (key === "include_out_of_stock" && $("selValidity")) {
          state.filters.validity = e.target.checked ? "all" : "active";
          $("selValidity").value = state.filters.validity;
        }
        if ((key === "only_market_deal" || key === "only_hidden_deal") && e.target.checked) {
          state.filters.min_discount = 0;
          $("selMinDiscount").value = "0";
          state.filters.sort = "market_discount";
          syncSortUI();
        }
        loadProducts(false);
      });
    }

    $("btnClearFilters").addEventListener("click", () => {
      state.filters = {
        rubro: "Todos",
        stores: [],
        sort: "recent",
        q: "",
        min_price: "",
        max_price: "",
        min_discount: 0,
        hours: "",
        validity: "active",
        size: "",
        only_promo: false,
        only_discount: false,
        include_out_of_stock: false,
        only_bugs: false,
        only_min: false,
        only_market_deal: false,
        only_hidden_deal: false,
        only_outlet: false,
      };
      syncSortUI();
      syncTimeUI();
      $("inpSearch").value = "";
      $("inpMinPrice").value = "";
      $("inpMaxPrice").value = "";
      $("selMinDiscount").value = "0";
      if ($("inpCustomHours")) $("inpCustomHours").value = "";
      if ($("selValidity")) $("selValidity").value = "active";
      $("inpSize").value = "";
      for (const [elId] of chkMap) $(elId).checked = false;
      renderRubros();
      renderStorePicker();
      loadProducts(false);
    });

    $("btnViewGrid").addEventListener("click", () => {
      state.view = "grid";
      $("btnViewGrid").classList.add("active");
      $("btnViewList").classList.remove("active");
      renderProducts();
    });
    $("btnViewList").addEventListener("click", () => {
      state.view = "list";
      $("btnViewList").classList.add("active");
      $("btnViewGrid").classList.remove("active");
      renderProducts();
    });

    $("btnLoadMore").addEventListener("click", () => loadProducts(true));

    // Product card actions
    $("productsContainer").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-action]");
      if (!btn) return;
      const { action, id } = btn.dataset;
      if (action === "detail") openDetailModal(id);
      else if (action === "compare") openCompareModal(id);
      else if (action === "copy") copyOffer(id);
    });

    // Stores matrix search & per-store rescan
    $("inpStoreMatrixSearch").addEventListener("input", (e) => renderStoresMatrix(e.target.value));
    $("storesMatrixBody").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-rescan]");
      if (btn) triggerScan(btn.dataset.rescan);
    });

    // Close modals
    document.querySelectorAll("[data-close]").forEach((btn) => {
      btn.addEventListener("click", () => $(btn.dataset.close).classList.add("hidden"));
    });
    document.querySelectorAll(".modal-backdrop").forEach((bg) => {
      bg.addEventListener("click", (e) => {
        if (e.target === bg) bg.classList.add("hidden");
      });
    });
  }

  async function boot() {
    initTheme();
    startPageOpenTimer();
    updateAlertBtn();
    renderRubros();
    bindEvents();
    try {
      await detectBackend();
      applyModeUI();
      await loadSummaryAndMeta();
      await loadProducts(false);
      if (state.mode === "live") {
        setInterval(() => loadSummaryAndMeta(), 45000);
      } else {
        // Auto-reload static snapshot every 45s so Chrome updates fast after each 4-min scan
        setInterval(() => reloadStaticSnapshot(), 45000);
      }
    } catch (err) {
      showToast("Error cargando datos: " + err.message);
    }
  }

  function reloadStaticSnapshot(manual = false) {
    if (window.location.protocol === "file:") {
      const old = document.getElementById("dynSnapshotScript");
      if (old) old.remove();
      const s = document.createElement("script");
      s.id = "dynSnapshotScript";
      s.src = "./data/snapshot_inline.js?v=" + Date.now();
      s.onload = () => {
        if (window.__INITIAL_SNAPSHOT__ && window.__INITIAL_SNAPSHOT__.generated_at !== state.snapshot?.generated_at) {
          state.snapshot = window.__INITIAL_SNAPSHOT__;
          loadSummaryAndMeta();
          loadProducts(false);
          resetPageOpenTimer();
          showToast("Precios actualizados automáticamente 🔄");
        } else if (manual) {
          resetPageOpenTimer();
          showToast("Ya estás viendo la última sincronización ✅");
        }
      };
      document.body.appendChild(s);
    } else {
      fetch("./data/snapshot.json?v=" + Date.now(), { cache: "no-store" })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data && data.generated_at !== state.snapshot?.generated_at) {
            state.snapshot = data;
            loadSummaryAndMeta();
            loadProducts(false);
            resetPageOpenTimer();
            showToast("Precios actualizados automáticamente 🔄");
          } else if (manual) {
            resetPageOpenTimer();
            showToast("Ya estás viendo la última sincronización ✅");
          }
        })
        .catch(() => {});
    }
  }

  boot();
})();
