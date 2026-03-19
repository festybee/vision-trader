// ── Trade Log ─────────────────────────────────────────────────

let tlCurrentPage = 1;
let tlPerPage     = 10;   // default — matches the per-page selector default

async function initTradeLog() {
  const sel = document.getElementById("tl-filter-symbol");
  if (sel && marketData.length) {
    marketData.forEach(p => {
      const opt = document.createElement("option");
      opt.value = p.symbol; opt.textContent = p.symbol;
      sel.appendChild(opt);
    });
  }
  await loadTradeLogStats();
  await loadTradeLog(1);
}

async function loadTradeLogStats() {
  try {
    const res = await apiFetch("/trade-log/stats");
    if (!res) return;
    const data = await res.json();
    if (!data || !data.overall) return;
    const o  = data.overall;
    const el = document.getElementById("tl-stats");
    if (!el) return;

    const statCard = (label, value, color) =>
      `<div style="background:var(--surface2);border:1px solid var(--border);border-radius:6px;padding:10px 16px;min-width:110px">
        <div style="font-size:0.65rem;color:var(--muted);text-transform:uppercase;letter-spacing:.07em;margin-bottom:4px">${label}</div>
        <div style="font-family:'Space Mono',monospace;font-size:1rem;font-weight:700;color:${color}">${value}</div>
      </div>`;

    const wr      = o.win_rate;
    const wrColor = wr >= 60 ? "var(--accent)" : wr >= 45 ? "var(--warn)" : "var(--danger)";
    el.innerHTML  =
      statCard("Total Signals",   o.total,    "var(--text)")   +
      statCard("Wins (TP hit)",   o.wins,     "var(--accent)") +
      statCard("Losses (SL hit)", o.losses,   "var(--danger)") +
      statCard("Win Rate",        `${wr}%`,   wrColor);
  } catch(e) { console.error("Trade log stats failed", e); }
}

function tlSetPerPage(n) {
  tlPerPage = parseInt(n);
  loadTradeLog(1);
}

async function loadTradeLog(page = 1) {
  tlCurrentPage = page;
  const symbol  = document.getElementById("tl-filter-symbol")?.value  || "";
  const outcome = document.getElementById("tl-filter-outcome")?.value || "";
  const tbody   = document.getElementById("trade-log-table");
  if (!tbody) return;

  tbody.innerHTML = `<tr><td colspan="10" class="loading">Loading…</td></tr>`;

  let url = `/trade-log?page=${page}&per_page=${tlPerPage}`;
  if (symbol)  url += `&symbol=${encodeURIComponent(symbol)}`;
  if (outcome) url += `&outcome=${encodeURIComponent(outcome)}`;

  try {
    const res = await apiFetch(url);
    if (!res) return;
    const data = await res.json();
    if (!data || !data.results) return;

    tbody.innerHTML = "";
    if (!data.results.length) {
      tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;padding:24px;color:var(--muted);font-size:0.82rem">No signals logged yet — they appear here as trades fire.</td></tr>`;
      renderTlPagination(0, 1, tlPerPage);
      return;
    }

    data.results.forEach(r => {
      const dirColor     = r.direction === "BUY" ? "var(--accent)" : "var(--danger)";
      const outcomeColor = {
        tp1_hit: "var(--accent)", tp2_hit: "var(--accent)",
        sl_hit:  "var(--danger)", pending: "var(--warn)", expired: "var(--muted)"
      }[r.outcome] || "var(--muted)";
      const riskCls = { High: "risk-high", Elevated: "risk-elevated", Moderate: "risk-moderate", Low: "risk-low" }[r.risk_level] || "";

      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td data-label="Pair" style="font-weight:600;font-family:'Space Mono',monospace;font-size:0.8rem">${r.symbol}</td>
        <td data-label="Dir" style="color:${dirColor};font-weight:700;font-family:'Space Mono',monospace;font-size:0.8rem">${r.direction}</td>
        <td data-label="Entry" style="font-family:'Space Mono',monospace;font-size:0.78rem">${r.entry || "—"}</td>
        <td data-label="SL" style="font-family:'Space Mono',monospace;font-size:0.78rem;color:var(--danger)">${r.stop_loss || "—"}<br><span style="color:var(--muted);font-size:0.68rem">${r.sl_pips ? r.sl_pips+"p" : ""}</span></td>
        <td data-label="TP1" style="font-family:'Space Mono',monospace;font-size:0.78rem;color:var(--accent)">${r.tp1 || "—"}<br><span style="color:var(--muted);font-size:0.68rem">${r.tp1_rr ? "R:R "+r.tp1_rr : ""}</span></td>
        <td data-label="TP2" style="font-family:'Space Mono',monospace;font-size:0.78rem;color:var(--accent)">${r.tp2 || "—"}</td>
        <td data-label="Session" style="font-size:0.78rem;color:var(--muted)">${r.session || "—"}</td>
        <td data-label="Risk"><span class="${riskCls}" style="font-size:0.78rem;font-weight:600">${r.risk_level || "—"}</span></td>
        <td data-label="Fired" style="font-size:0.75rem;color:var(--muted);white-space:nowrap">${r.fired_at || "—"}</td>
        <td data-label="Outcome" style="color:${outcomeColor};font-weight:600;font-size:0.78rem;white-space:nowrap">${r.outcome_label}</td>`;
      tbody.appendChild(tr);
    });

    renderTlPagination(data.total, data.page, data.per_page);
  } catch(e) {
    tbody.innerHTML = `<tr><td colspan="10" style="color:var(--danger);padding:16px">Failed to load trade log.</td></tr>`;
    console.error("Trade log failed", e);
  }
}

function renderTlPagination(total, page, perPage) {
  const el = document.getElementById("tl-pagination");
  if (!el) return;

  const pages = Math.ceil(total / perPage);

  // Always show the count summary
  const start = total === 0 ? 0 : (page - 1) * perPage + 1;
  const end   = Math.min(page * perPage, total);
  const summary = `<span style="font-size:0.72rem;color:var(--muted);font-family:'Space Mono',monospace;margin-right:auto;align-self:center">${start}–${end} of ${total}</span>`;

  if (pages <= 1) {
    el.innerHTML = total > 0 ? summary : "";
    return;
  }

  const btn = (label, targetPage, active = false, disabled = false) => {
    const style = [
      `font-family:'Space Mono',monospace`,
      `font-size:0.72rem`,
      `padding:5px 10px`,
      `border-radius:4px`,
      `border:1px solid var(--border)`,
      `cursor:${disabled ? "default" : "pointer"}`,
      `background:${active ? "var(--accent)" : "var(--surface3)"}`,
      `color:${active ? "#000" : disabled ? "var(--border)" : "var(--muted)"}`,
      `min-width:32px`,
      `text-align:center`
    ].join(";");
    const click = disabled ? "" : `onclick="loadTradeLog(${targetPage})"`;
    return `<button style="${style}" ${click} ${disabled ? "disabled" : ""}>${label}</button>`;
  };

  // Build page number list with ellipsis for large page counts
  const pageNums = [];
  if (pages <= 7) {
    for (let i = 1; i <= pages; i++) pageNums.push(i);
  } else {
    // Always show first, last, current, and neighbours
    const show = new Set([1, pages, page, page - 1, page + 1].filter(n => n >= 1 && n <= pages));
    const sorted = [...show].sort((a, b) => a - b);
    for (let i = 0; i < sorted.length; i++) {
      pageNums.push(sorted[i]);
      // Insert ellipsis if there's a gap
      if (i < sorted.length - 1 && sorted[i + 1] - sorted[i] > 1) {
        pageNums.push("...");
      }
    }
  }

  let html = summary;
  html += btn("←", page - 1, false, page === 1);
  for (const p of pageNums) {
    if (p === "...") {
      html += `<span style="padding:5px 4px;color:var(--muted);font-size:0.72rem;font-family:'Space Mono',monospace">…</span>`;
    } else {
      html += btn(p, p, p === page);
    }
  }
  html += btn("→", page + 1, false, page === pages);

  el.innerHTML = html;
}