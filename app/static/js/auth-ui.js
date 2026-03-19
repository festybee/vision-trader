// ── Auth UI — login, register, logout, dashboard show ────────

function switchTab(tab) {
  document.querySelectorAll(".auth-tab").forEach(t => t.classList.remove("active"));
  document.querySelectorAll(".auth-panel").forEach(p => p.classList.remove("active"));
  document.getElementById("tab-" + tab).classList.add("active");
  document.getElementById("panel-" + tab).classList.add("active");
  document.getElementById("login-error").textContent = "";
  document.getElementById("reg-error").textContent = "";
  document.getElementById("reg-success").textContent = "";
}

async function doLogin() {
  const email    = document.getElementById("login-email").value.trim();
  const password = document.getElementById("login-password").value;
  const errEl    = document.getElementById("login-error");
  const btn      = document.getElementById("login-btn");
  errEl.textContent = "";

  if (!email || !password) {
    errEl.textContent = "Please enter your email and password.";
    return;
  }

  btn.disabled = true;
  btn.textContent = "Signing in...";
  try {
    const res = await fetch("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const data = await res.json();
    if (!res.ok) {
      errEl.textContent = parseApiError(data, "Login failed");
      return;
    }
    setToken(data.access_token);
    if (data.refresh_token) localStorage.setItem("refresh_token", data.refresh_token);
    localStorage.setItem("is_paid", data.is_paid);
    isPaid = data.is_paid;
    // Redirect to pair detail page if coming from a Telegram alert link
    const nextUrl = new URLSearchParams(window.location.search).get("next");
    if (nextUrl && nextUrl.startsWith("/pair/")) { window.location.href = nextUrl; return; }
    showDashboard(email, data.is_paid);
  } catch (err) {
    errEl.textContent = "Connection error. Is the server running?";
  } finally {
    btn.disabled = false;
    btn.textContent = "Sign In";
  }
}

async function doRegister() {
  const email    = document.getElementById("reg-email").value.trim();
  const password = document.getElementById("reg-password").value;
  const confirm  = document.getElementById("reg-confirm").value;
  const errEl    = document.getElementById("reg-error");
  const okEl     = document.getElementById("reg-success");
  const btn      = document.getElementById("reg-btn");
  errEl.textContent = "";
  okEl.textContent  = "";

  if (!email || !password) { errEl.textContent = "Email and password are required."; return; }
  if (password.length < 8)  { errEl.textContent = "Password must be at least 8 characters."; return; }
  if (password !== confirm)  { errEl.textContent = "Passwords do not match."; return; }

  btn.disabled = true;
  btn.textContent = "Creating account...";
  try {
    const res = await fetch("/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const data = await res.json();
    if (!res.ok) {
      errEl.textContent = parseApiError(data, "Registration failed.");
      return;
    }
    okEl.textContent = "Account created! Signing you in...";
    document.getElementById("login-email").value    = email;
    document.getElementById("login-password").value = password;
    setTimeout(() => { switchTab("signin"); doLogin(); }, 1000);
  } catch (err) {
    errEl.textContent = "Connection error. Is the server running?";
  } finally {
    btn.disabled = false;
    btn.textContent = "Create Account";
  }
}

document.getElementById("reg-confirm").addEventListener("keydown", e => {
  if (e.key === "Enter") doRegister();
});
document.getElementById("login-password").addEventListener("keydown", e => {
  if (e.key === "Enter") doLogin();
});

function doLogout() {
  clearAuth();
  document.getElementById("topbar").style.display       = "none";
  document.getElementById("dashboard").style.display    = "none";
  const overlay = document.getElementById("login-overlay");
  overlay.classList.remove("hidden");
  overlay.style.display = "flex";   // re-show after display:none default
  document.getElementById("login-email").value    = "";
  document.getElementById("login-password").value = "";
}

function showDashboard(email, paid) {
  const overlay = document.getElementById("login-overlay");
  overlay.classList.add("hidden");
  // Also set display:none immediately — the opacity transition is 0.4s
  // which is still visible as a flicker on fast connections. display:none
  // cuts it instantly since the overlay is already transparent after the
  // class is added (transition starts from current opacity, which is 0
  // when navigating back from pair detail where JS pre-hid it).
  overlay.style.display = "none";
  document.getElementById("topbar").style.display    = "flex";
  document.getElementById("dashboard").style.display = "block";
  document.getElementById("topbar-email").textContent = email;
  document.getElementById("tz-display").textContent   = timezone;
  const badge = document.getElementById("topbar-badge");
  badge.textContent = paid ? "PRO" : "FREE";
  badge.className   = "badge " + (paid ? "badge-pro" : "badge-free");
  if (!paid) document.getElementById("upgrade-banner").style.display = "flex";
  startDashboard();
}

async function triggerUpgrade() {
  const btn = document.querySelector(".btn-upgrade");
  if (btn) { btn.disabled = true; btn.textContent = "Redirecting..."; }
  try {
    const res = await apiFetch("/create-checkout-session", { method: "POST" });
    if (!res) return;
    const data = await res.json();
    if (!data.sessionId) { alert("Could not create checkout session. Please try again."); return; }
    const stripe = Stripe("pk_test_YOUR_PUBLISHABLE_KEY_HERE");
    const { error } = await stripe.redirectToCheckout({ sessionId: data.sessionId });
    if (error) { console.error("Stripe error:", error); alert(error.message); }
  } catch (err) {
    console.error("Upgrade error:", err);
    alert("Something went wrong. Please try again.");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Upgrade to Pro — £7/mo"; }
  }
}