// ── Dashboard entry point ─────────────────────────────────────
// Depends on: state.js, auth.js, auth-ui.js, sessions.js,
//             market.js, commodities.js, alerts.js, tradelog.js

// Apply saved theme immediately (before DOMContentLoaded)
if (localStorage.getItem("theme") === "light") {
  document.body.classList.add("light");
  document.addEventListener("DOMContentLoaded", () => {
    const btn = document.getElementById("theme-btn");
    if (btn) btn.textContent = "☀️";
  });
}

function toggleTheme() {
  const isLight = document.body.classList.toggle("light");
  document.getElementById("theme-btn").textContent = isLight ? "☀️" : "🌙";
  localStorage.setItem("theme", isLight ? "light" : "dark");
}

function startDashboard() {
  fetchSessions().then(() => tickCountdowns());
  fetchMarket();
  loadFeatureFlags();
  if (isPaid) initTradeLog();
  setInterval(fetchSessions, 60000);   // resync server time every 60s
  setInterval(fetchMarket, 60000);     // cache-only — no API cost
  setInterval(() => {
    if (commoditiesEnabled && activeMarket === "commodity") fetchCommodities();
  }, 300000);
  setInterval(tickCountdowns, 1000);    // 30s — minute precision sufficient
}

// Auto-login if a valid token exists in localStorage
(function checkExistingSession() {
  const token = getToken();
  if (token) {
    isPaid = localStorage.getItem("is_paid") === "true";
    fetch("/sessions/active", { headers: { Authorization: `Bearer ${token}` } })
      .then(r => {
        if (r.ok) showDashboard(isPaid ? "Pro Member" : "Free Member", isPaid);
        else clearAuth();
      })
      .catch(() => clearAuth());
  }
})();