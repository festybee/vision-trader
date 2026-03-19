// ── Sessions — fetch, render, countdown ──────────────────────

function formatSeconds(s) {
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return `${h}h ${String(m).padStart(2, "0")}m`;
}

function makeId(name) {
  return name.replace(/\s+/g, "");
}

async function fetchSessions() {
  try {
    const fetchStart = Date.now();
    const res = await apiFetch(`/sessions/table?timezone=${encodeURIComponent(timezone)}`);
    if (!res) return;
    if (!res.ok) throw new Error(res.statusText);
    const data = await res.json();
    sessionData = data.sessions;
    // Anchor server time to local Date.now() — immune to setInterval drift
    const fetchEnd = Date.now();
    const serverMs = new Date(data.local_time.replace(" ", "T") + "Z").getTime();
    serverTimeOffset = serverMs - ((fetchStart + fetchEnd) / 2);
    renderSessions();
  } catch (err) {
    console.error("Sessions fetch failed:", err);
  }
}

function renderSessions() {
  const tbody = document.getElementById("session-table");
  tbody.innerHTML = "";
  if (sessionData.length && sessionData[0].market_closed) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td colspan="5" style="text-align:center;padding:20px;color:var(--warn);font-family:'Space Mono',monospace;font-size:0.85rem">🔴 Market Closed &nbsp;|&nbsp; Opens Sunday 22:00 UTC &nbsp;|&nbsp; <span id="cd-market">${formatSeconds(sessionData[0].seconds_remaining)}</span></td>`;
    tbody.appendChild(tr);
    return;
  }
  sessionData.forEach(session => {
    const tr = document.createElement("tr");
    if (session.is_active) tr.classList.add("active-session");
    tr.innerHTML = `
      <td style="font-weight:600">${session.is_active ? '<span class="active-dot"></span>' : ""}${session.name}</td>
      <td class="mono" style="font-size:0.8rem">${session.open_local}</td>
      <td class="mono" style="font-size:0.8rem">${session.close_local}</td>
      <td class="${session.is_active ? "status-active" : "status-inactive"}">${session.is_active ? "Active" : "Inactive"}</td>
      <td class="countdown" id="cd-${makeId(session.name)}">${formatSeconds(session.seconds_remaining)}</td>`;
    tbody.appendChild(tr);
  });
}

function tickCountdowns() {
  const serverNow  = new Date(Date.now() + serverTimeOffset);
  const browserNow = new Date();
  const utcParts   = browserNow.toUTCString().replace("GMT", "UTC").split(" ");

  document.getElementById("utc-time").textContent =
    utcParts.slice(1, 3).join(" ") + " " + utcParts[4].slice(0, 5) + " UTC";
  document.getElementById("local-time").textContent =
    browserNow.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  sessionData.forEach(session => {
    const target  = session.is_active ? new Date(session.close_local) : new Date(session.open_local);
    const seconds = Math.floor((target - serverNow) / 1000);
    if (seconds <= 0) { fetchSessions(); return; }
    const el = document.getElementById(`cd-${makeId(session.name)}`);
    if (el) el.textContent = formatSeconds(seconds);
  });

  // Weekend market-open countdown
  const marketEl = document.getElementById("cd-market");
  if (marketEl && sessionData.length && sessionData[0].market_closed) {
    marketEl.textContent = formatSeconds(sessionData[0].seconds_remaining);
  }
}
