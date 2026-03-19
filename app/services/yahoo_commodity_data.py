"""
app/services/yahoo_commodity_data.py
──────────────────────────────────────────────────────────────────────
Yahoo Finance adapter for commodity candle data.

Replaces TwelveData for commodity symbols (Coffee, Corn, Wheat) which
are not available on the TwelveData Grow plan.

Returns data in the SAME format as get_time_series() so
commodity_state_engine.py needs zero changes to its calculation logic.

TwelveData format (newest first):
  [{"datetime": "2026-03-16 10:00:00", "open": "467.1", "high": "467.3",
    "low": "459.8", "close": "460.4"}, ...]

Yahoo Finance symbols:
  Coffee → KC=F   (~291 c/lb)
  Corn   → ZC=F   (~453 c/bu)
  Wheat  → ZW=F   (~600 c/bu)
"""

import time
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

try:
    import yfinance as yf
    _YF_AVAILABLE = True
except ImportError:
    _YF_AVAILABLE = False
    logger.warning("yfinance not installed — commodity data unavailable. Run: pip install yfinance")

# ── Symbol mapping ────────────────────────────────────────────────────────────
# Maps VisionTrader internal commodity names to Yahoo Finance ticker symbols
YAHOO_SYMBOLS = {
    "KC1":  "KC=F",   # Coffee futures (ICE)
    "C_1":  "ZC=F",   # Corn futures (CME)
    "W_1":  "ZW=F",   # Wheat futures (CME)
}

# ── Interval mapping: TwelveData format → Yahoo Finance format ────────────────
INTERVAL_MAP = {
    "1day":  "1d",
    "4h":    "1h",    # Yahoo doesn't have 4h — use 1h as closest
    "1h":    "1h",
    "15min": "15m",
    "5min":  "5m",
}

# ── Period map: how much history to request based on outputsize + interval ────
def _yahoo_period(interval: str, outputsize: int) -> str:
    """
    Yahoo Finance requires a 'period' or 'start' date rather than outputsize.
    We estimate the period needed based on interval and outputsize.
    """
    if interval == "1d":
        days = max(outputsize + 5, 30)       # add buffer for weekends/holidays
        if days <= 30:  return "1mo"
        if days <= 60:  return "2mo"
        if days <= 90:  return "3mo"
        return "6mo"
    elif interval in ("1h", "90m"):
        days = max((outputsize // 6) + 3, 7) # ~6 candles/trading hour
        if days <= 7:   return "7d"
        if days <= 30:  return "1mo"
        return "3mo"
    elif interval in ("5m", "15m", "30m"):
        # Yahoo Finance only allows 60 days max for intraday
        days = max((outputsize // 78) + 2, 5) # ~78 5min candles per day
        if days <= 5:   return "5d"
        if days <= 30:  return "1mo"
        return "60d"
    return "1mo"


# ── In-memory cache ───────────────────────────────────────────────────────────
# Same TTL logic as market_data.py — expires at the next candle boundary
_yf_cache: dict = {}

INTERVAL_SECONDS = {
    "5m":  300,
    "15m": 900,
    "1h":  3600,
    "1d":  86400,
}

def _next_boundary(yf_interval: str) -> float:
    duration = INTERVAL_SECONDS.get(yf_interval)
    if not duration:
        return time.time() + 900
    epoch   = datetime.now(timezone.utc).timestamp()
    elapsed = epoch % duration
    return epoch + (duration - elapsed) + 2


def _cache_key(api_symbol: str, interval: str, outputsize: int) -> str:
    return f"yf_{api_symbol}_{interval}_{outputsize}"


def _is_cache_valid(key: str) -> bool:
    entry = _yf_cache.get(key)
    if not entry:
        return False
    return time.time() < entry["expires_at"]


def _store_cache(key: str, data: list, yf_interval: str) -> None:
    _yf_cache[key] = {
        "data":       data,
        "expires_at": _next_boundary(yf_interval),
    }


# ── Core fetch function ───────────────────────────────────────────────────────

def get_yahoo_candles(api_symbol: str, interval: str, outputsize: int) -> list:
    """
    Fetch commodity candles from Yahoo Finance.

    Args:
        api_symbol  : TwelveData api_symbol from config (e.g. "KC1", "C_1", "W_1")
        interval    : TwelveData interval string (e.g. "5min", "1day")
        outputsize  : number of candles to return (newest first)

    Returns:
        List of candle dicts in TwelveData format, newest first.
        Returns [] if Yahoo Finance is unavailable or symbol not mapped.
    """
    if not _YF_AVAILABLE:
        return []

    yahoo_sym = YAHOO_SYMBOLS.get(api_symbol)
    if not yahoo_sym:
        logger.warning(f"No Yahoo Finance mapping for api_symbol '{api_symbol}'")
        return []

    yf_interval = INTERVAL_MAP.get(interval, "1d")
    cache_key   = _cache_key(api_symbol, yf_interval, outputsize)

    if _is_cache_valid(cache_key):
        return _yf_cache[cache_key]["data"][:outputsize]

    period = _yahoo_period(yf_interval, outputsize)

    try:
        df = yf.download(
            yahoo_sym,
            period=period,
            interval=yf_interval,
            progress=False,
            auto_adjust=True,
        )

        if df is None or df.empty:
            logger.warning(f"Yahoo Finance returned empty data for {yahoo_sym}/{yf_interval}")
            return []

        # Handle multi-level column names (newer yfinance versions return
        # MultiIndex columns when downloading a single ticker with auto_adjust)
        def _col(name: str):
            for c in df.columns:
                if name in str(c):
                    return c
            return None

        open_c  = _col("Open")
        high_c  = _col("High")
        low_c   = _col("Low")
        close_c = _col("Close")

        if not all([open_c, high_c, low_c, close_c]):
            logger.error(f"Yahoo Finance unexpected columns for {yahoo_sym}: {df.columns.tolist()}")
            return []

        candles = []
        for ts, row in df.iterrows():
            try:
                # Timestamp may be timezone-aware — normalise to string
                if hasattr(ts, 'strftime'):
                    dt_str = ts.strftime("%Y-%m-%d %H:%M:%S")
                else:
                    dt_str = str(ts)

                candles.append({
                    "datetime": dt_str,
                    "open":     str(round(float(row[open_c]),  5)),
                    "high":     str(round(float(row[high_c]),  5)),
                    "low":      str(round(float(row[low_c]),   5)),
                    "close":    str(round(float(row[close_c]), 5)),
                })
            except (TypeError, ValueError):
                continue  # skip malformed rows

        # TwelveData returns newest first — reverse the chronological Yahoo data
        candles.reverse()

        # Trim to requested size
        candles = candles[:outputsize]

        _store_cache(cache_key, candles, yf_interval)
        logger.debug(f"Yahoo Finance cached {len(candles)} candles for {yahoo_sym}/{yf_interval}")
        return candles

    except Exception as e:
        logger.error(f"Yahoo Finance fetch error for {yahoo_sym}/{yf_interval}: {e}", exc_info=True)
        return []


def is_yahoo_symbol(api_symbol: str) -> bool:
    """Returns True if this api_symbol should be fetched from Yahoo Finance."""
    return api_symbol in YAHOO_SYMBOLS