// ── Auth helpers & API wrapper ────────────────────────────────

function getToken() {
  return localStorage.getItem("access_token");
}
function setToken(t) {
  localStorage.setItem("access_token", t);
}
function clearAuth() {
  localStorage.removeItem("access_token");
  localStorage.removeItem("refresh_token");
  localStorage.removeItem("is_paid");
}
function authHeaders() {
  return {
    Authorization: `Bearer ${getToken()}`,
    "Content-Type": "application/json",
  };
}

// Attempt to get a new access token using the stored refresh token.
// Returns true on success, false if refresh token is also expired/missing.
async function refreshAccessToken() {
  const rt = localStorage.getItem("refresh_token");
  if (!rt) return false;
  try {
    const res = await fetch(`/auth/refresh?refresh_token=${encodeURIComponent(rt)}`, {
      method: "POST"
    });
    if (!res.ok) return false;
    const data = await res.json();
    if (data.access_token) {
      setToken(data.access_token);
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

// Central fetch wrapper — retries once with a refreshed token on 401.
// Only calls doLogout() if the refresh also fails.
async function apiFetch(url, options = {}) {
  options.headers = { ...authHeaders(), ...(options.headers || {}) };
  let res = await fetch(url, options);
  if (res.status === 401) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      options.headers = { ...authHeaders(), ...(options.headers || {}) };
      res = await fetch(url, options);
    }
    if (res.status === 401) {
      doLogout();
      return null;
    }
  }
  return res;
}

// Safely extract a readable message from FastAPI error responses.
// detail can be a string or an array of validation error objects (422).
function parseApiError(data, fallback = "Something went wrong") {
  if (!data) return fallback;
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail.map(e => e.msg || JSON.stringify(e)).join(", ");
  }
  return fallback;
}
