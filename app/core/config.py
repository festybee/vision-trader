import os

TWELVEDATA_API_KEY = os.getenv("TWELVEDATA_API_KEY")

LONDON_TIMEZONE = "Europe/London"

CACHE_TTL_SECONDS = 900  # fallback for unknown intervals

# ── Background refresh interval ──────────────────────────────
# Controls how often the server proactively refreshes market data.
# The background task aligns to clean clock boundaries on startup
# so changing this value is all that's needed to adjust cadence.
# Must divide evenly into 3600 (e.g. 300, 900, 1800, 3600)
REFRESH_INTERVAL_SECONDS = 900  # 15 min — change to 300 for 5 min etc.


# ── Pair session profiles ─────────────────────────────
# asia_london_ny : AUD/NZD pairs — Asian session is a primary execution window
# london_ny      : All other majors — London and NY only, Asian = setup only
#
# JPY noted here as a reminder: despite being Asian currency,
# USD/JPY is a London/NY primary pair and is intentionally london_ny.
ASIA_CURRENCIES = {"AUD", "NZD", "SGD", "HKD", "CNH"}  # reference only

SYMBOL_PROFILES = {
    # London/NY driven pairs
    "GBP/USD": "london_ny",
    "EUR/USD": "london_ny",
    "USD/JPY": "london_ny",
    # "EUR/JPY": "london_ny",
    # "USD/CAD": "london_ny",
    # "GBP/CHF": "london_ny",
    # "EUR/CAD": "london_ny",
    # Asia/London/NY pairs
    # "AUD/USD": "asia_london_ny",
    # "NZD/USD": "asia_london_ny",
    # "AUD/JPY": "asia_london_ny",
    # "NZD/JPY": "asia_london_ny",
}

def get_pair_profile(symbol: str) -> str:
    """Return session profile for a symbol. Defaults to london_ny for unknown pairs."""
    return SYMBOL_PROFILES.get(symbol, "london_ny")


# ── Forex pairs ───────────────────────────────────────
# Derived automatically — add new pairs to SYMBOL_PROFILES only
SYMBOLS = list(SYMBOL_PROFILES.keys())


# ── Commodity feature flag ────────────────────────────────────
# Set COMMODITIES_ENABLED=true in .env to enable the commodity
# service. Set to false (or omit) to disable it entirely.
# When disabled: API returns 503, dashboard tab is hidden.
COMMODITIES_ENABLED = os.getenv("COMMODITIES_ENABLED", "false").lower() == "true"

# ── Commodity API symbol resolver ─────────────────────────────
def get_commodity_api_symbol(symbol: str) -> str:
    """Return the TwelveData API symbol for a commodity key."""
    return COMMODITY_SESSIONS.get(symbol, {}).get("api_symbol", symbol)

# ── Commodity symbols ─────────────────────────────────────────
COMMODITY_SYMBOLS = [
    "COFFEE",
    "CORN",
    "WHEAT"
]

# ── Commodity exchange config ─────────────────────────────────
# All times are London time (Europe/London), Mon–Fri.
#
# CME commodities (Corn, Wheat) have two sessions:
#   overnight: electronic pre-market (runs from prior evening)
#   regular:   pit/main session (highest liquidity)
#
# ICE commodities (Coffee) have a single session window.
#
# tick_value:  USD value of one minimum tick per contract
# tick_size:   minimum price movement in price units
# unit:        display label for ADR / price column
COMMODITY_SESSIONS = {
    "COFFEE": {
        "display_name": "Coffee",
        "api_symbol":   "KC1!",          # TwelveData futures symbol, use KC1 on launch
        "exchange":     "ICE",
        "type":         "single",        # single session window
        "regular": {
            "open":  (10, 15),
            "close": (18, 30)
        },
        "unit":       "c/lb",
        "tick_size":   0.05,
        "tick_value":  18.75             # USD per tick per contract
    },
    "CORN": {
        "display_name": "Corn",
        "api_symbol":   "ZC1!",          # TwelveData futures symbol, use C_1 on launch
        "exchange":     "CME",
        "type":         "split",          # overnight + regular
        "overnight": {
            "open":  (1, 0),
            "close": (7, 45)
        },
        "regular": {
            "open":  (9, 30),
            "close": (19, 45)
        },
        "unit":       "c/bu",
        "tick_size":   0.25,
        "tick_value":  12.50
    },
    "WHEAT": {
        "display_name": "Wheat",
        "api_symbol":   "ZW1!",          # TwelveData futures symbol use c on launch
        "exchange":     "CME",
        "type":         "split",
        "overnight": {
            "open":  (1, 0),
            "close": (7, 45)
        },
        "regular": {
            "open":  (9, 30),
            "close": (19, 45)
        },
        "unit":       "c/bu",
        "tick_size":   0.25,
        "tick_value":  12.50
    }
}

# ── Stop Loss configuration ───────────────────────────────────
# Hybrid ATR + minimum floor approach:
#   SL buffer = max(ATR × ATR_SL_MULTIPLIER, SL_MIN_PIPS)
#
# ATR_SL_MULTIPLIER: how many ATRs to place the SL away from entry.
#   1.0 = 1× ATR (tight), 1.5 = standard, 2.0 = wide/safe
#   Higher = wider SL, better survival on volatile days, lower RR
ATR_SL_MULTIPLIER = 1.5

# SL_MIN_PIPS: explicit overrides for majors only.
# Engine uses rule-based logic for everything else:
#   JPY pairs  → 15 pips
#   All others → 10 pips
# Only add a pair here if it needs a non-standard floor.
SL_MIN_PIPS = {
    "EUR/USD": 8,     # tightest spread — 8 pip floor sufficient
    "NZD/USD": 10,    # spread can be 1.5-2p — 6p SL gets eaten alive
    "NZD/JPY": 15,    # same spread issue on NZD crosses
}

# ── Minimum Risk:Reward threshold ────────────────────────────
# Setups below this RR are suppressed — levels hidden on dashboard.
# Week 1 analysis: all winners had RR >= 1.4, raising to 1.5 removes
# marginal 1.2-1.4 setups that were consistently losing.
MIN_RR_THRESHOLD = 1.5