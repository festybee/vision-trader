// ── Shared global state ───────────────────────────────────────
// Loaded first — all other JS files read/write these variables.

const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;

let sessionData      = [];
let marketData       = [];
let serverTimeOffset = 0;   // ms: server UTC - local Date.now()
let isPaid           = false;

// Commodity state (owned by commodities.js)
let commoditiesEnabled = false;
let activeMarket       = "forex";
let commodityData      = [];
