// ── Alert Settings Modal ──────────────────────────────────────

function openAlerts() {
  document.getElementById("alerts-modal").style.display = "flex";
  loadAlertPrefs();
}

function closeAlerts() {
  document.getElementById("alerts-modal").style.display = "none";
}

document.addEventListener("click", function(e) {
  const modal = document.getElementById("alerts-modal");
  if (e.target === modal) closeAlerts();
});

async function loadAlertPrefs() {
  try {
    const data = await apiFetch("/alerts/preferences");
    if (!data) return;
    document.getElementById("al-sweep").checked     = data.alert_sweep;
    document.getElementById("al-breakout").checked  = data.alert_breakout;
    document.getElementById("al-session").checked   = data.alert_session;
    document.getElementById("al-trade").checked     = data.alert_trade_signal;
    document.getElementById("al-pairs").value       = data.pairs || "all";
    document.getElementById("al-telegram-id").value = data.telegram_chat_id || "";

    const statusEl = document.getElementById("al-telegram-status");
    if (!data.bot_configured) {
      statusEl.textContent = "⚠️ Bot token not set on server — contact support.";
      statusEl.style.color = "var(--warn)";
    } else if (data.telegram_configured) {
      statusEl.textContent = "✅ Telegram connected";
      statusEl.style.color = "var(--accent)";
    } else {
      statusEl.textContent = "Not yet configured";
    }
  } catch (e) {
    console.error("Failed to load alert prefs", e);
  }
}

async function saveAlerts() {
  const statusEl = document.getElementById("al-status");
  statusEl.textContent = "Saving…";
  const payload = {
    alert_sweep:        document.getElementById("al-sweep").checked,
    alert_breakout:     document.getElementById("al-breakout").checked,
    alert_session:      document.getElementById("al-session").checked,
    alert_trade_signal: document.getElementById("al-trade").checked,
    pairs:              document.getElementById("al-pairs").value.trim() || "all",
    telegram_chat_id:   document.getElementById("al-telegram-id").value.trim(),
  };
  const data = await apiFetch("/alerts/preferences", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (data?.ok) {
    statusEl.textContent = "✅ Saved";
    const chatId   = data.preferences?.telegram_chat_id;
    const tgStatus = document.getElementById("al-telegram-status");
    tgStatus.textContent = chatId ? "✅ Telegram connected" : "Not yet configured";
    tgStatus.style.color = chatId ? "var(--accent)" : "var(--muted)";
  } else {
    statusEl.textContent = "❌ Failed to save";
  }
  setTimeout(() => { statusEl.textContent = ""; }, 3000);
}

async function testAlert() {
  const statusEl = document.getElementById("al-status");
  statusEl.textContent = "Sending test…";
  const data = await apiFetch("/alerts/test", { method: "POST" });
  statusEl.textContent = data?.ok
    ? "✅ Test sent — check Telegram"
    : `❌ ${data?.message || "Failed"}`;
  setTimeout(() => { statusEl.textContent = ""; }, 4000);
}
