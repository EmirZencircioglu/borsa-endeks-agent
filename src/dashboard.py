from __future__ import annotations

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <title>Canlı Borsa &amp; Dünya Endeksleri</title>
  <script src="https://telegram.org/js/telegram-web-app.js"></script>
  <style>
    :root {
      --bg: #0b101b;
      --card: #131b2c;
      --card-hover: #1a253b;
      --border: #22304a;
      --text: #edf2ff;
      --muted: #8b9bb8;
      --green: #16c784;
      --green-bg: rgba(22, 199, 132, 0.14);
      --red: #ea3943;
      --red-bg: rgba(234, 57, 67, 0.14);
      --accent: #3b82f6;
      --gold: #f59e0b;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.4;
      -webkit-font-smoothing: antialiased;
      padding-bottom: 40px;
    }
    .container { max-width: 1120px; margin: 0 auto; padding: 14px; }
    .topbar {
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 10px; padding: 14px 16px; background: var(--card); border: 1px solid var(--border);
      border-radius: 14px; margin-bottom: 12px;
    }
    .title-wrap { display: flex; align-items: center; gap: 10px; }
    .live-dot {
      width: 10px; height: 10px; border-radius: 50%; background: var(--green);
      box-shadow: 0 0 0 0 rgba(22, 199, 132, 0.7);
      animation: pulse 1.6s infinite;
    }
    .live-dot.paused { background: var(--gold); animation: none; }
    @keyframes pulse {
      0% { box-shadow: 0 0 0 0 rgba(22, 199, 132, 0.7); }
      70% { box-shadow: 0 0 0 9px rgba(22, 199, 132, 0); }
      100% { box-shadow: 0 0 0 0 rgba(22, 199, 132, 0); }
    }
    h1 { font-size: 1.05rem; font-weight: 700; letter-spacing: 0.2px; }
    .meta-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 0.8rem; color: var(--muted); }
    .badge {
      padding: 3px 9px; border-radius: 999px; font-size: 0.75rem; font-weight: 600;
      background: #1b2740; border: 1px solid var(--border); color: var(--text);
    }
    .btn {
      background: #1d2b45; color: var(--text); border: 1px solid var(--border);
      padding: 6px 11px; border-radius: 9px; font-size: 0.78rem; font-weight: 600;
      cursor: pointer; transition: 0.15s;
    }
    .btn:hover { background: #26385a; }
    .btn.active { background: var(--accent); border-color: var(--accent); }

    /* Hero KPI cards */
    .hero-grid {
      display: grid; grid-template-columns: repeat(auto-fill, minmax(145px, 1fr));
      gap: 9px; margin-bottom: 14px;
    }
    .hero-card {
      background: var(--card); border: 1px solid var(--border); border-radius: 12px;
      padding: 10px 12px; cursor: pointer; transition: background 0.25s, transform 0.12s;
    }
    .hero-card:hover { background: var(--card-hover); transform: translateY(-1px); }
    .hero-top { display: flex; justify-content: space-between; align-items: center; font-size: 0.74rem; color: var(--muted); }
    .hero-code { font-weight: 700; color: var(--text); font-size: 0.82rem; }
    .hero-price { font-size: 1.05rem; font-weight: 700; margin: 4px 0 2px; font-variant-numeric: tabular-nums; }
    .hero-chg { font-size: 0.8rem; font-weight: 700; font-variant-numeric: tabular-nums; }

    /* Controls */
    .controls {
      display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; align-items: center;
    }
    .search-box {
      flex: 1; min-width: 190px; background: var(--card); border: 1px solid var(--border);
      color: var(--text); padding: 9px 12px; border-radius: 10px; font-size: 0.86rem; outline: none;
    }
    .search-box:focus { border-color: var(--accent); }
    select.sort-select {
      background: var(--card); border: 1px solid var(--border); color: var(--text);
      padding: 9px 10px; border-radius: 10px; font-size: 0.82rem; outline: none;
    }

    /* Tabs */
    .tabs {
      display: flex; gap: 6px; overflow-x: auto; padding-bottom: 6px; margin-bottom: 10px;
      scrollbar-width: thin;
    }
    .tab {
      white-space: nowrap; padding: 7px 12px; border-radius: 999px;
      background: var(--card); border: 1px solid var(--border);
      color: var(--muted); font-size: 0.78rem; font-weight: 600; cursor: pointer;
    }
    .tab.active { background: var(--accent); border-color: var(--accent); color: #fff; }

    /* Table */
    .table-wrap {
      background: var(--card); border: 1px solid var(--border); border-radius: 14px;
      overflow-x: auto;
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th {
      text-align: left; padding: 10px 12px; font-size: 0.74rem; text-transform: uppercase;
      letter-spacing: 0.4px; color: var(--muted); border-bottom: 1px solid var(--border);
      white-space: nowrap;
    }
    th.num, td.num { text-align: right; font-variant-numeric: tabular-nums; }
    td { padding: 10px 12px; border-bottom: 1px solid rgba(34, 48, 74, 0.55); white-space: nowrap; }
    tr.data-row { cursor: pointer; transition: background 0.35s; }
    tr.data-row:hover { background: var(--card-hover); }
    tr.flash-up { background: rgba(22, 199, 132, 0.25) !important; }
    tr.flash-down { background: rgba(234, 57, 67, 0.25) !important; }
    .hero-card.flash-up { background: rgba(22, 199, 132, 0.24) !important; }
    .hero-card.flash-down { background: rgba(234, 57, 67, 0.24) !important; }

    .sym-code { font-weight: 700; color: var(--text); }
    .sym-name { font-size: 0.75rem; color: var(--muted); display: block; max-width: 190px; overflow: hidden; text-overflow: ellipsis; }
    .pill {
      display: inline-block; padding: 3px 8px; border-radius: 7px; font-weight: 700; font-size: 0.8rem;
    }
    .up { color: var(--green); }
    .down { color: var(--red); }
    .flat { color: var(--muted); }
    .pill.up { background: var(--green-bg); color: var(--green); }
    .pill.down { background: var(--red-bg); color: var(--red); }
    .pill.flat { background: rgba(139, 155, 184, 0.14); color: var(--muted); }

    .src-tag { font-size: 0.7rem; color: var(--muted); }
    .stream-tag { color: var(--green); font-weight: 600; }

    /* Modal */
    .modal-backdrop {
      position: fixed; inset: 0; background: rgba(5, 9, 18, 0.72);
      display: none; align-items: flex-end; justify-content: center; z-index: 50;
      padding: 12px;
    }
    .modal-backdrop.open { display: flex; }
    @media (min-width: 640px) { .modal-backdrop { align-items: center; } }
    .modal {
      width: 100%; max-width: 460px; background: #141e33; border: 1px solid var(--border);
      border-radius: 16px; padding: 18px; box-shadow: 0 20px 50px rgba(0, 0, 0, 0.5);
    }
    .modal-head { display: flex; justify-content: space-between; align-items: start; margin-bottom: 12px; }
    .modal-close { background: none; border: none; color: var(--muted); font-size: 1.4rem; cursor: pointer; }
    .kv-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 12px; }
    .kv { background: #0e1525; border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px; }
    .kv-label { font-size: 0.7rem; color: var(--muted); }
    .kv-val { font-size: 0.9rem; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }
    .hide-sm { display: table-cell; }
    @media (max-width: 640px) { .hide-sm { display: none; } }
  </style>
</head>
<body>
  <div class="container">
    <div class="topbar">
      <div>
        <div class="title-wrap">
          <span id="liveDot" class="live-dot"></span>
          <h1>CANLI BORSA &amp; DÜNYA ENDEKSLERİ</h1>
        </div>
        <div class="meta-row" style="margin-top: 6px;">
          <span id="sessionBadge" class="badge">Bağlanıyor...</span>
          <span id="clockText">--:--:-- TSİ</span>
          <span id="countText">0 endeks</span>
        </div>
      </div>
      <div style="display:flex; gap:6px; align-items:center;">
        <button id="toggleLiveBtn" class="btn active">⚡ Canlı: 2 sn</button>
        <button id="refreshBtn" class="btn">🔄 Yenile</button>
      </div>
    </div>

    <div id="heroGrid" class="hero-grid"></div>

    <div class="controls">
      <input id="searchInput" class="search-box" type="search" placeholder="Endeks ara: XU100, XBANK, SPX, Altın, DAX..." />
      <select id="sortSelect" class="sort-select">
        <option value="default">Sırala: Katalog</option>
        <option value="pct_desc">En Çok Yükselen</option>
        <option value="pct_asc">En Çok Düşen</option>
        <option value="vol_desc">İşlem Hacmi (TL)</option>
      </select>
    </div>

    <div id="tabs" class="tabs"></div>

    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Endeks</th>
            <th class="num">Son Fiyat</th>
            <th class="num">Günlük %</th>
            <th class="num hide-sm">Gün Aralığı</th>
            <th class="num hide-sm">Hacim / RSI</th>
            <th class="num hide-sm">Kaynak</th>
          </tr>
        </thead>
        <tbody id="tableBody">
          <tr><td colspan="6" style="text-align:center; padding:24px; color:var(--muted);">Canlı veriler yükleniyor...</td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <div id="modalBackdrop" class="modal-backdrop">
    <div class="modal">
      <div class="modal-head">
        <div>
          <div id="modalTitle" style="font-size:1.05rem; font-weight:700;"></div>
          <div id="modalSub" style="font-size:0.78rem; color:var(--muted); margin-top:2px;"></div>
        </div>
        <button id="modalClose" class="modal-close">&times;</button>
      </div>
      <div id="modalPriceRow" style="display:flex; align-items:baseline; gap:10px;"></div>
      <div id="modalGrid" class="kv-grid"></div>
    </div>
  </div>

  <script>
    if (window.Telegram && window.Telegram.WebApp) {
      try {
        window.Telegram.WebApp.ready();
        window.Telegram.WebApp.expand();
      } catch (_) {}
    }

    const TABS = [
      { id: "featured", label: "⭐ Öne Çıkanlar" },
      { id: "bist_ana", label: "🇹🇷 BIST Ana" },
      { id: "bist_sektor", label: "🏭 BIST Sektör" },
      { id: "bist_katilim_ozel", label: "🟢 Katılım & Özel" },
      { id: "bist_sehir", label: "🏙️ Şehir" },
      { id: "global_us", label: "🇺🇸 ABD" },
      { id: "global_eu", label: "🇪🇺 Avrupa" },
      { id: "global_asia", label: "🌏 Asya" },
      { id: "global_em", label: "🌎 Gelişen" },
      { id: "macro", label: "💱 Makro & Kur" },
      { id: "all", label: "📋 Tümü (102)" },
    ];
    const HERO_CODES = ["XU100", "XU030", "XBANK", "XUSIN", "SPX", "NDX", "DAX", "USDTRY", "GOLD", "VIX"];

    let activeTab = "featured";
    let searchQuery = "";
    let sortMode = "default";
    let liveEnabled = true;
    let allQuotes = [];
    let prevPrices = {};
    let selectedCode = null;
    let pollTimer = null;

    function fmtNum(val, currency) {
      if (val === null || val === undefined) return "-";
      const decimals = (val < 10 && (currency === "TRY" || currency === "USD")) ? 4 : 2;
      return Number(val).toLocaleString("tr-TR", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    }
    function fmtPct(val) {
      if (val === null || val === undefined) return "-";
      const sign = val > 0 ? "+" : "";
      return sign + Number(val).toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + "%";
    }
    function fmtVol(v) {
      if (!v || v <= 0) return null;
      if (v >= 1e9) return (v / 1e9).toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " Mlr ₺";
      if (v >= 1e6) return (v / 1e6).toLocaleString("tr-TR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + " Mn ₺";
      return Math.round(v).toLocaleString("tr-TR") + " ₺";
    }
    function clsFor(chg, code) {
      if (chg === null || chg === undefined) return "flat";
      const eff = code === "VIX" ? -chg : chg;
      if (eff > 0.02) return "up";
      if (eff < -0.02) return "down";
      return "flat";
    }

    function renderTabs() {
      const el = document.getElementById("tabs");
      el.innerHTML = TABS.map(t =>
        `<button class="tab ${t.id === activeTab ? "active" : ""}" data-tab="${t.id}">${t.label}</button>`
      ).join("");
      el.querySelectorAll(".tab").forEach(btn => {
        btn.addEventListener("click", () => {
          activeTab = btn.dataset.tab;
          renderTabs();
          renderTable();
        });
      });
    }

    function renderHero(flashes) {
      const byCode = Object.fromEntries(allQuotes.map(q => [q.code, q]));
      const grid = document.getElementById("heroGrid");
      grid.innerHTML = HERO_CODES.filter(c => byCode[c]).map(c => {
        const q = byCode[c];
        const cls = clsFor(q.change_pct, q.code);
        const fl = flashes[c] ? ` flash-${flashes[c]}` : "";
        return `
          <div class="hero-card${fl}" data-code="${q.code}">
            <div class="hero-top">
              <span class="hero-code">${q.code}</span>
              <span>${q.update_mode === "streaming" ? "⚡" : ""}</span>
            </div>
            <div class="hero-price">${fmtNum(q.price, q.currency)}</div>
            <div class="hero-chg ${cls}">${fmtPct(q.change_pct)}</div>
          </div>`;
      }).join("");
      grid.querySelectorAll(".hero-card").forEach(card => {
        card.addEventListener("click", () => openModal(card.dataset.code));
      });
    }

    function filterQuotes() {
      let list = allQuotes.slice();
      if (searchQuery) {
        const sq = searchQuery.toLowerCase();
        list = list.filter(q => q.code.toLowerCase().includes(sq) || q.name.toLowerCase().includes(sq));
      } else if (activeTab === "featured") {
        list = list.filter(q => q.ticker_featured);
      } else if (activeTab === "bist_katilim_ozel") {
        list = list.filter(q => q.group === "bist_katilim" || q.group === "bist_ozel");
      } else if (activeTab !== "all") {
        list = list.filter(q => q.group === activeTab);
      }

      if (sortMode === "pct_desc") {
        list.sort((a, b) => (b.change_pct ?? -9999) - (a.change_pct ?? -9999));
      } else if (sortMode === "pct_asc") {
        list.sort((a, b) => (a.change_pct ?? 9999) - (b.change_pct ?? 9999));
      } else if (sortMode === "vol_desc") {
        list.sort((a, b) => (b.volume_tl ?? 0) - (a.volume_tl ?? 0));
      }
      return list;
    }

    function renderTable(flashes = {}) {
      const rows = filterQuotes();
      const tbody = document.getElementById("tableBody");
      if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; padding:24px; color:var(--muted);">Eşleşen endeks bulunamadı.</td></tr>`;
        return;
      }
      tbody.innerHTML = rows.map(q => {
        const cls = clsFor(q.change_pct, q.code);
        const fl = flashes[q.code] ? ` flash-${flashes[q.code]}` : "";
        const rangeStr = (q.low && q.high) ? `${fmtNum(q.low, q.currency)} – ${fmtNum(q.high, q.currency)}` : "-";
        const volStr = fmtVol(q.volume_tl);
        const extraStr = volStr ? volStr : (q.rsi !== null && q.rsi !== undefined ? `RSI ${q.rsi.toFixed(1)}` : "-");
        const isLive = q.update_mode === "streaming";
        return `
          <tr class="data-row${fl}" data-code="${q.code}">
            <td>
              <span class="sym-code">${q.code}</span>
              <span class="sym-name">${q.name}</span>
            </td>
            <td class="num" style="font-weight:700;">${fmtNum(q.price, q.currency)}</td>
            <td class="num"><span class="pill ${cls}">${fmtPct(q.change_pct)}</span></td>
            <td class="num hide-sm" style="color:var(--muted); font-size:0.78rem;">${rangeStr}</td>
            <td class="num hide-sm" style="font-size:0.78rem;">${extraStr}</td>
            <td class="num hide-sm"><span class="src-tag ${isLive ? "stream-tag" : ""}">${isLive ? "⚡ Canlı" : q.source}</span></td>
          </tr>`;
      }).join("");
      tbody.querySelectorAll("tr.data-row").forEach(tr => {
        tr.addEventListener("click", () => openModal(tr.dataset.code));
      });
    }

    function openModal(code) {
      const q = allQuotes.find(x => x.code === code);
      if (!q) return;
      selectedCode = code;
      const cls = clsFor(q.change_pct, q.code);
      document.getElementById("modalTitle").textContent = `${q.name} (${q.code})`;
      document.getElementById("modalSub").textContent = `${q.source} · ${q.update_mode === "streaming" ? "Canlı Akış" : "Piyasa Akışı"}`;
      document.getElementById("modalPriceRow").innerHTML = `
        <span style="font-size:1.5rem; font-weight:800; font-variant-numeric:tabular-nums;">${fmtNum(q.price, q.currency)}</span>
        <span class="pill ${cls}" style="font-size:0.9rem;">${fmtPct(q.change_pct)}</span>
      `;
      const items = [
        ["Önceki Kapanış", fmtNum(q.prev_close, q.currency)],
        ["Açılış", fmtNum(q.open_price, q.currency)],
        ["Gün İçi Düşük", fmtNum(q.low, q.currency)],
        ["Gün İçi Yüksek", fmtNum(q.high, q.currency)],
        ["İşlem Hacmi", fmtVol(q.volume_tl) || "-"],
        ["RSI (14) / Teknik", q.rsi !== null && q.rsi !== undefined ? `${q.rsi.toFixed(1)} · ${q.tech_signal_tr || "-"}` : "-"],
        ["Haftalık / Aylık", `${fmtPct(q.week_change_pct)} / ${fmtPct(q.month_change_pct)}`],
        ["Yılbaşı (YTD)", fmtPct(q.ytd_change_pct)],
        ["52H Düşük", fmtNum(q.year_low, q.currency)],
        ["52H Yüksek", fmtNum(q.year_high, q.currency)],
      ];
      document.getElementById("modalGrid").innerHTML = items.map(([k, v]) =>
        `<div class="kv"><div class="kv-label">${k}</div><div class="kv-val">${v}</div></div>`
      ).join("");
      document.getElementById("modalBackdrop").classList.add("open");
    }

    async function fetchQuotes(forceLive = true) {
      try {
        const res = await fetch(`/api/quotes${forceLive ? "?live=1" : ""}`, { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        const flashes = {};
        for (const q of data.quotes || []) {
          const prev = prevPrices[q.code];
          if (prev !== undefined && prev !== q.price) {
            flashes[q.code] = q.price > prev ? "up" : "down";
          }
          prevPrices[q.code] = q.price;
        }
        allQuotes = data.quotes || [];
        document.getElementById("sessionBadge").textContent = data.session_badge || "-";
        document.getElementById("countText").textContent = `${allQuotes.length} endeks`;
        renderHero(flashes);
        renderTable(flashes);
        if (selectedCode && document.getElementById("modalBackdrop").classList.contains("open")) {
          openModal(selectedCode);
        }
      } catch (err) {
        console.error("Veri çekme hatası:", err);
      }
    }

    function updateClock() {
      try {
        const now = new Date();
        const trTime = now.toLocaleTimeString("tr-TR", { timeZone: "Europe/Istanbul", hour12: false });
        document.getElementById("clockText").textContent = `${trTime} TSİ`;
      } catch (_) {}
    }

    function startPolling() {
      if (pollTimer) clearInterval(pollTimer);
      pollTimer = setInterval(() => {
        if (liveEnabled && !document.hidden) fetchQuotes(true);
      }, 2000);
    }

    document.getElementById("toggleLiveBtn").addEventListener("click", (e) => {
      liveEnabled = !liveEnabled;
      e.target.classList.toggle("active", liveEnabled);
      e.target.textContent = liveEnabled ? "⚡ Canlı: 2 sn" : "⏸ Duraklatıldı";
      document.getElementById("liveDot").classList.toggle("paused", !liveEnabled);
    });
    document.getElementById("refreshBtn").addEventListener("click", () => fetchQuotes(true));
    document.getElementById("searchInput").addEventListener("input", (e) => {
      searchQuery = e.target.value.trim();
      renderTable();
    });
    document.getElementById("sortSelect").addEventListener("change", (e) => {
      sortMode = e.target.value;
      renderTable();
    });
    document.getElementById("modalClose").addEventListener("click", () => {
      document.getElementById("modalBackdrop").classList.remove("open");
      selectedCode = null;
    });
    document.getElementById("modalBackdrop").addEventListener("click", (e) => {
      if (e.target.id === "modalBackdrop") {
        document.getElementById("modalBackdrop").classList.remove("open");
        selectedCode = null;
      }
    });

    renderTabs();
    updateClock();
    setInterval(updateClock, 1000);
    fetchQuotes(true);
    startPolling();
  </script>
</body>
</html>
"""
