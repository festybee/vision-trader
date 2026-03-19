// ── Forex market — fetch & render ────────────────────────────

async function fetchMarket() {
  if (!isPaid) {
    // Free tier — single pair, standard fetch
    try {
      const res = await apiFetch("/market/preview");
      if (!res) return;
      if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
      const data = await res.json();
      marketData = [data];
      renderMarket();
    } catch (err) {
      console.error("Market preview failed:", err);
    }
    return;
  }

  // Pro tier — streaming endpoint renders pairs as they arrive
  // Each line is a complete JSON object (ndjson)
  try {
    const token = localStorage.getItem("access_token");
    const res = await fetch("/market/stream", {
      headers: { Authorization: `Bearer ${token}` }
    });

    if (res.status === 401) { doLogout(); return; }
    if (res.status === 403) {
      const tbody = document.getElementById("market-table");
      tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:20px;color:var(--warn);font-family:'Space Mono',monospace;font-size:0.82rem">
        Subscription not yet active — log out and back in to refresh.</td></tr>`;
      return;
    }
    if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);

    marketData = [];
    const reader  = res.body.getReader();
    const decoder = new TextDecoder();
    let   buffer  = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop(); // keep incomplete last line

      for (const line of lines) {
        if (!line.trim()) continue;
        try {
          const pair = JSON.parse(line);
          // Update or append this pair in marketData
          const idx = marketData.findIndex(p => p.symbol === pair.symbol);
          if (idx >= 0) marketData[idx] = pair;
          else marketData.push(pair);
          // Re-render immediately so trader sees each pair as it loads
          renderMarket();
        } catch (e) {
          console.warn("Stream parse error:", e);
        }
      }
    }
  } catch (err) {
    console.error("Market stream failed:", err);
    const tbody = document.getElementById("market-table");
    tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:20px;color:var(--danger);font-family:'Space Mono',monospace;font-size:0.82rem">
      Failed to load — ${err.message}</td></tr>`;
  }
}

// ── Cell helpers ──────────────────────────────────────────────

function lockedCell() {
  return `<span class="locked-cell">🔒 Pro</span>`;
}

function staleTag(stale) {
  return stale
    ? `<span style="color:var(--muted);font-size:0.68rem;margin-left:4px">(stale)</span>`
    : "";
}

function riskBadge(level) {
  if (!level) return "—";
  const cls = { High: "risk-high", Moderate: "risk-moderate", Low: "risk-low", Elevated: "risk-elevated" }[level] || "";
  return `<span class="${cls}" style="font-weight:600">${level}</span>`;
}

function freshnessTag(candles_ago) {
  if (candles_ago == null) return "";
  const h = Number(candles_ago);
  if (h <= 2) return `<span style="background:var(--accent);color:#000;font-size:0.62rem;font-weight:700;padding:1px 6px;border-radius:3px">🟢 FRESH</span>`;
  if (h <= 6) return `<span style="background:var(--warn);color:#000;font-size:0.62rem;font-weight:700;padding:1px 6px;border-radius:3px">🟡 AGING</span>`;
  return `<span style="background:var(--danger);color:#fff;font-size:0.62rem;font-weight:700;padding:1px 6px;border-radius:3px">🔴 STALE</span>`;
}

function sweepCell(liquidity, isLocked) {
  if (isLocked) return lockedCell();
  const ev = liquidity?.event || "—", stale = liquidity?.stale, ago = liquidity?.candles_ago;
  let c = "var(--text)";
  if (ev === "Asian High Swept") c = "var(--danger)";
  if (ev === "Asian Low Swept")  c = "var(--accent)";
  const agoTxt = ago != null
    ? `<br><span style="color:var(--muted);font-size:0.68rem">${ago}h ago</span>` : "";
  return `<span style="color:${c};font-size:0.8rem">${ev}</span>${agoTxt}${staleTag(stale)}`;
}

function breakoutCell(breakout, isLocked) {
  if (isLocked) return lockedCell();
  const bo = breakout?.breakout || "—", stale = breakout?.stale, ago = breakout?.candles_ago;
  let c = "var(--text)";
  if (bo === "Bullish Breakout") c = "var(--accent)";
  if (bo === "Bearish Breakout") c = "var(--danger)";
  const agoTxt = ago != null
    ? `<br><span style="color:var(--muted);font-size:0.68rem">${ago}h ago</span>` : "";
  return `<span style="color:${c};font-size:0.8rem">${bo}</span>${agoTxt}${staleTag(stale)}`;
}

function biasCell(pair, isLocked) {
  if (isLocked) return lockedCell();
  const bias = pair.environment?.market_context || "—";
  let c = "var(--text)";
  if (bias.includes("Sell"))     c = "var(--danger)";
  if (bias.includes("Buy"))      c = "var(--accent)";
  if (bias.includes("Reversion")) c = "var(--warn)";
  if (bias.includes("Neutral"))  c = "var(--muted)";
  // Directional bias — link to pair detail page
  const isDirectional = bias.includes("Buy") || bias.includes("Sell");
  if (isDirectional) {
    const slug   = encodeURIComponent(pair.symbol);
    const tok    = getToken();
    const tokStr = tok ? ("?token=" + encodeURIComponent(tok)) : "";
    const href   = "/pair/" + slug + tokStr;
    return `<a href="${href}" style="color:${c};font-size:0.78rem;font-weight:600;text-decoration:none;border-bottom:1px dashed ${c};padding-bottom:1px" title="View ${pair.symbol} detail">${bias} ↗</a>`;
  }
  return `<span style="color:${c};font-size:0.78rem;font-weight:600">${bias}</span>`;
}

function pricePositionCell(pair, isLocked) {
  if (isLocked) return lockedCell();
  const vsA = pair.price?.vs_asian_range || "—", vsP = pair.price?.vs_prev_day || "—";
  let c = "var(--text)";
  if (vsA === "Above Asian Range") c = "var(--accent)";
  if (vsA === "Below Asian Range") c = "var(--danger)";
  return `<span style="color:${c};font-size:0.75rem">${vsA}</span><br><span style="color:var(--muted);font-size:0.68rem">${vsP}</span>`;
}

// ── Main forex table renderer ─────────────────────────────────

function _buildRow(pair) {
  const adrPct   = Number(pair.range?.adr_percent_used || 0);
  const adrPips  = pair.range?.adr_pips ? `${pair.range.adr_pips}p` : "";
  const isJpy    = pair.symbol?.includes("JPY");
  const priceDp  = isJpy ? 3 : 5;
  const rawPrice = pair.price?.close ? Number(pair.price.close) : null;
  const price    = rawPrice ? rawPrice.toFixed(priceDp) : "—";
  const liveDot  = pair.price?.is_live
    ? `<span title="Live price" style="display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--accent);margin-left:4px;vertical-align:middle"></span>`
    : `<span title="Last candle close — live price unavailable" style="display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--muted);margin-left:4px;vertical-align:middle"></span>`;
  const isLocked = !!pair.locked;
  let adrC = "var(--accent)";
  if (adrPct > 80)  adrC = "var(--warn)";
  if (adrPct > 100) adrC = "var(--danger)";
  const pairToken = getToken() ? ("?token=" + encodeURIComponent(getToken())) : "";
  const pairHref  = "/pair/" + encodeURIComponent(pair.symbol) + pairToken;
  const tr = document.createElement("tr");
  tr.dataset.symbol = pair.symbol;
  tr.innerHTML = `
    <td data-label="Pair" style="font-weight:600;font-family:'Space Mono',monospace;font-size:0.82rem"><a href="${pairHref}" style="color:var(--accent);text-decoration:none" title="View detail">${pair.symbol}</a></td>
    <td data-label="Price" class="mono" style="font-size:0.8rem">${price}${liveDot}</td>
    <td data-label="Session" style="font-size:0.8rem">${pair.session?.state || "—"}</td>
    <td data-label="ADR"><span style="color:${adrC};font-family:'Space Mono',monospace;font-size:0.8rem">${adrPct.toFixed(1)}%</span><br><span style="color:var(--muted);font-size:0.68rem">${adrPips}</span></td>
    <td data-label="vs Range">${pricePositionCell(pair, isLocked)}</td>
    <td data-label="Sweep">${sweepCell(pair.liquidity, isLocked)}</td>
    <td data-label="Breakout">${breakoutCell(pair.breakout, isLocked)}</td>
    <td data-label="Bias">${biasCell(pair, isLocked)}</td>
    <td data-label="Risk">${isLocked ? lockedCell() : riskBadge(pair.guidance?.risk_level)}</td>`;
  return tr;
}

function renderMarket() {
  const tbody = document.getElementById("market-table");

  if (!marketData.length || marketData[0].market_closed) {
    tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:20px;color:var(--warn);font-family:'Space Mono',monospace;font-size:0.85rem">🔴 Market closed — no data available until Sunday 22:00 UTC</td></tr>`;
    return;
  }

  // Clear the loading placeholder on first data arrival only
  // After that, update rows in place so clicks are never interrupted
  const hasRealRows = tbody.querySelector("tr[data-symbol]");
  if (!hasRealRows) tbody.innerHTML = "";

  marketData.forEach(pair => {
    const newRow = _buildRow(pair);
    const existing = tbody.querySelector(`tr[data-symbol="${CSS.escape(pair.symbol)}"]`);
    if (existing) {
      existing.innerHTML = newRow.innerHTML;
    } else {
      tbody.appendChild(newRow);
    }
  });
}