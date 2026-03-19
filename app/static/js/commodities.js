// ── Feature flags & commodity market ─────────────────────────

async function loadFeatureFlags() {
  try {
    const res = await apiFetch("/features");
    if (!res || !res.ok) return;
    const flags = await res.json();
    commoditiesEnabled = flags.commodities_enabled === true;
    if (commoditiesEnabled) {
      const tabBar = document.getElementById("market-tabs");
      if (tabBar && !document.getElementById("tab-commodity")) {
        const btn = document.createElement("button");
        btn.className   = "market-tab";
        btn.id          = "tab-commodity";
        btn.textContent = "Commodities";
        btn.onclick     = () => switchMarket("commodity");
        tabBar.appendChild(btn);
      }
    }
  } catch (e) {
    console.warn("Feature flags unavailable:", e);
  }
}

function switchMarket(type) {
  activeMarket = type;
  document.querySelectorAll(".market-tab").forEach(t => t.classList.remove("active"));
  const activeTab = document.getElementById("tab-" + type);
  if (activeTab) activeTab.classList.add("active");
  document.getElementById("forex-table-wrap").style.display     = type === "forex"     ? "" : "none";
  document.getElementById("commodity-table-wrap").style.display = type === "commodity" ? "" : "none";
  if (type === "commodity" && commodityData.length === 0) fetchCommodities();
}

async function fetchCommodities() {
  if (!commoditiesEnabled) return;
  const endpoint = isPaid ? "/market/commodities" : "/market/commodities/preview";
  try {
    const res = await apiFetch(endpoint);
    if (!res) return;
    if (res.status === 503) {
      commoditiesEnabled = false;
      const tab = document.getElementById("tab-commodity");
      if (tab) tab.remove();
      switchMarket("forex");
      return;
    }
    if (res.status === 500) {
      const errText = "Server error loading commodities — check API symbols in config.py and server logs.";
      const tbody = document.getElementById("commodity-table");
      if (tbody) tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:20px;color:var(--danger);font-family:'Space Mono',monospace;font-size:0.82rem">${errText}</td></tr>`;
      else console.error("Commodity 500:", errText);
      return;
    }
    if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
    const data = await res.json();
    commodityData = isPaid ? data : [data];
    renderCommodities();
  } catch (err) {
    console.error("Commodity fetch failed:", err);
    const tbody = document.getElementById("commodity-table");
    if (tbody) tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:20px;color:var(--danger);font-family:'Space Mono',monospace;font-size:0.82rem">Failed to load commodities — ${err.message}</td></tr>`;
  }
}

function renderCommodities() {
  const tbody = document.getElementById("commodity-table");
  tbody.innerHTML = "";

  if (!commodityData.length || commodityData.every(p => p.market_closed)) {
    tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:20px;color:var(--warn);font-family:'Space Mono',monospace;font-size:0.85rem">🔴 All exchanges closed — no commodity data available</td></tr>`;
    document.getElementById("commodity-guidance-panel").innerHTML =
      `<div class="guidance-card" style="grid-column:1/-1;text-align:center;color:var(--muted)">All exchanges closed. Data resumes on next trading day.</div>`;
    document.getElementById("commodity-levels-panel").innerHTML = "";
    return;
  }

  commodityData.forEach(pair => {
    if (pair.market_closed) {
      const exchange = pair.session?.exchange || "Exchange";
      const nextOpen = pair.session?.minutes_to_open ? `Opens in ${pair.session.minutes_to_open}m` : "Closed";
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td style="font-weight:600;font-family:'Space Mono',monospace;font-size:0.82rem">${pair.symbol}</td>
        <td colspan="8" style="color:var(--muted);font-size:0.8rem">🔴 ${exchange} closed — ${nextOpen}</td>`;
      tbody.appendChild(tr);
      return;
    }

    const isLocked = !!pair.locked;
    const price    = pair.price?.close ? Number(pair.price.close).toFixed(2) : "—";
    const sessState = pair.session?.state || "—";
    const exchange  = pair.session?.exchange || "—";
    const unit      = pair.range?.unit || "";
    const adrPct    = Number(pair.range?.adr_percent_used || 0);
    const adrVal    = pair.range?.adr_value != null ? `${pair.range.adr_value}${unit}` : "—";
    let adrC = "var(--accent)";
    if (adrPct > 80)  adrC = "var(--warn)";
    if (adrPct > 100) adrC = "var(--danger)";
    const adrCell = `<span style="color:${adrC};font-family:'Space Mono',monospace;font-size:0.8rem">${adrPct.toFixed(1)}%</span><br><span style="color:var(--muted);font-size:0.68rem">${isLocked ? "" : adrVal}</span>`;

    const dayRangeCell = isLocked ? lockedCell() : (() => {
      const dh = pair.range?.day_high  != null ? Number(pair.range.day_high).toFixed(2)  : "—";
      const dl = pair.range?.day_low   != null ? Number(pair.range.day_low).toFixed(2)   : "—";
      const dr = pair.range?.day_range != null ? `${Number(pair.range.day_range).toFixed(2)}${unit}` : "—";
      return `<span style="color:var(--danger);font-family:'Space Mono',monospace;font-size:0.75rem">${dh}</span> <span style="color:var(--muted)">/</span> <span style="color:var(--accent);font-family:'Space Mono',monospace;font-size:0.75rem">${dl}</span><br><span style="color:var(--muted);font-size:0.68rem">Rng: ${dr}</span>`;
    })();

    const trendCell = isLocked ? lockedCell() : (() => {
      const dir = pair.trend?.direction || "—", str = pair.trend?.strength || "";
      let tc = "var(--muted)";
      if (dir === "Bullish") tc = "var(--accent)";
      if (dir === "Bearish") tc = "var(--danger)";
      return `<span style="color:${tc};font-weight:600;font-size:0.8rem">${dir}</span><br><span style="color:var(--muted);font-size:0.68rem">${str}</span>`;
    })();

    const volCell = isLocked ? lockedCell() : (() => {
      const vs  = pair.volatility?.state || "—";
      const atr = pair.volatility?.atr_m5 != null ? `ATR: ${pair.volatility.atr_m5}` : "";
      let vc = "var(--text)";
      if (vs === "Expanding")   vc = "var(--warn)";
      if (vs === "Contracting") vc = "var(--muted)";
      return `<span style="color:${vc};font-size:0.8rem">${vs}</span><br><span style="color:var(--muted);font-size:0.68rem">${atr}</span>`;
    })();

    const ovnSweepCell = isLocked ? lockedCell() : (() => {
      const ev = pair.ovn_sweep?.event || "—";
      let sc = "var(--text)";
      if (ev === "Overnight High Swept") sc = "var(--danger)";
      if (ev === "Overnight Low Swept")  sc = "var(--accent)";
      if (ev === "Both Levels Swept")    sc = "var(--warn)";
      if (ev === "No Overnight Data" || ev === "No Sweep") sc = "var(--muted)";
      return `<span style="color:${sc};font-size:0.78rem">${ev}</span>`;
    })();

    const minsOpen  = pair.session?.minutes_open;
    const minsClose = pair.session?.minutes_to_close;
    const timingStr = minsOpen != null
      ? `<br><span style="color:var(--muted);font-size:0.68rem">${minsOpen}m in · ${minsClose}m left</span>` : "";

    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td data-label="Symbol" style="font-weight:600;font-family:'Space Mono',monospace;font-size:0.82rem">${pair.symbol}</td>
      <td data-label="Price" class="mono" style="font-size:0.8rem">${price}</td>
      <td data-label="Session" style="font-size:0.78rem">${sessState}<br><span style="color:var(--muted);font-size:0.68rem">${exchange}${timingStr}</span></td>
      <td data-label="ADR">${adrCell}</td>
      <td data-label="Day Range">${dayRangeCell}</td>
      <td data-label="Trend">${trendCell}</td>
      <td data-label="Volatility">${volCell}</td>
      <td data-label="Sweep">${ovnSweepCell}</td>
      <td data-label="Risk">${isLocked ? lockedCell() : riskBadge(pair.guidance?.risk_level)}</td>`;
    tbody.appendChild(tr);
  });

  renderCommodityLevels();
  renderCommodityGuidance();
}

function renderCommodityLevels() {
  const panel = document.getElementById("commodity-levels-panel");
  panel.innerHTML = "";
  commodityData.forEach(pair => {
    const card = document.createElement("div");
    card.className = "guidance-card";
    if (pair.locked) {
      card.innerHTML = `<h3>${pair.symbol} — Levels</h3><div style="color:var(--warn);font-size:0.8rem">🔒 Upgrade to Pro for key levels</div>`;
    } else {
      const r = pair.range || {}, ovn = pair.overnight || {}, unit = r.unit || "";
      const fmt = (v, dp = 2) => v != null ? Number(v).toFixed(dp) : "—";
      const tickCtx = r.tick_size && r.tick_value
        ? `1 tick = ${r.tick_size}${unit} = $${r.tick_value}/contract` : "";
      card.innerHTML = `
        <h3>${pair.symbol} <span style="color:var(--muted);font-size:0.75rem;font-weight:400">${unit}</span></h3>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 16px;font-size:0.8rem;margin-top:8px">
          <div><div style="color:var(--muted);font-size:0.68rem;text-transform:uppercase;letter-spacing:.05em;margin-bottom:2px">Current Price</div><div class="mono" style="font-weight:600">${fmt(pair.price?.close)}</div></div>
          <div><div style="color:var(--muted);font-size:0.68rem;text-transform:uppercase;letter-spacing:.05em;margin-bottom:2px">14D ADR</div><div class="mono" style="color:var(--warn)">${fmt(r.adr_value)}${unit} <span style="color:var(--muted);font-size:0.68rem">(${r.adr_ticks ?? "—"} ticks)</span></div></div>
          <div><div style="color:var(--muted);font-size:0.68rem;text-transform:uppercase;letter-spacing:.05em;margin-bottom:2px">Today High</div><div class="mono" style="color:var(--danger)">${fmt(r.day_high)}</div></div>
          <div><div style="color:var(--muted);font-size:0.68rem;text-transform:uppercase;letter-spacing:.05em;margin-bottom:2px">Today Low</div><div class="mono" style="color:var(--accent)">${fmt(r.day_low)}</div></div>
          <div><div style="color:var(--muted);font-size:0.68rem;text-transform:uppercase;letter-spacing:.05em;margin-bottom:2px">Ovn High</div><div class="mono" style="color:var(--danger)">${fmt(ovn.overnight_high)}</div></div>
          <div><div style="color:var(--muted);font-size:0.68rem;text-transform:uppercase;letter-spacing:.05em;margin-bottom:2px">Ovn Low</div><div class="mono" style="color:var(--accent)">${fmt(ovn.overnight_low)}</div></div>
          <div><div style="color:var(--muted);font-size:0.68rem;text-transform:uppercase;letter-spacing:.05em;margin-bottom:2px">Prev Day High</div><div class="mono" style="color:var(--danger)">${fmt(r.prev_day_high)}</div></div>
          <div><div style="color:var(--muted);font-size:0.68rem;text-transform:uppercase;letter-spacing:.05em;margin-bottom:2px">Prev Day Low</div><div class="mono" style="color:var(--accent)">${fmt(r.prev_day_low)}</div></div>
        </div>
        ${tickCtx ? `<div style="color:var(--muted);font-size:0.68rem;margin-top:10px;border-top:1px solid var(--border);padding-top:8px">${tickCtx}</div>` : ""}`;
    }
    panel.appendChild(card);
  });
}

function renderCommodityGuidance() {
  const panel = document.getElementById("commodity-guidance-panel");
  panel.innerHTML = "";
  commodityData.forEach(pair => {
    const card = document.createElement("div");
    card.className = "guidance-card";
    if (pair.locked) {
      card.innerHTML = `
        <h3>${pair.symbol}</h3>
        <div style="color:var(--warn);font-size:0.8rem;margin-bottom:8px">🔒 Full guidance available on Pro</div>
        <div style="font-size:0.78rem;color:var(--muted)">Session state and ADR shown above. Upgrade for M5 trend, overnight sweep analysis and actionable guidance.</div>`;
    } else {
      const g = pair.guidance || {}, bias = g.bias || "";
      let bc = "var(--text)";
      if (bias.includes("Sell") || bias === "Bearish") bc = "var(--danger)";
      if (bias.includes("Buy")  || bias === "Bullish") bc = "var(--accent)";
      if (bias === "Wait" || bias === "Avoid" || bias === "Conflicted") bc = "var(--warn)";
      const riskCls = { High: "risk-high", Moderate: "risk-moderate", Low: "risk-low", Elevated: "risk-elevated" }[g.risk_level] || "";
      card.innerHTML = `
        <h3>${pair.symbol} <span style="color:var(--muted);font-size:0.72rem;font-weight:400">M5</span></h3>
        <div style="color:${bc};font-weight:600;font-size:0.85rem;margin-bottom:8px">${bias}</div>
        <div class="summary">${g.summary || "—"}</div>
        <div class="risk ${riskCls}" style="margin-top:6px">Risk: ${g.risk_level || "—"}</div>
        <div class="notes">${g.note || ""}</div>`;
    }
    panel.appendChild(card);
  });
}