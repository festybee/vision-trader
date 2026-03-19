"""
market_data.py
──────────────────────────────────────────────────────────────────────────────
TwelveData candle + price cache with batch API support.

KEY CHANGE — batch_warm_cache():
  TwelveData accepts comma-separated symbols in one request:
    ?symbol=GBP/USD,EUR/USD,USD/JPY&interval=1h&outputsize=150
  This means 10 pairs in 1 API call instead of 10 separate calls.
  For 3 intervals the cold-cache cost is 3 credits total regardless of
  how many pairs you have.

  With 10 pairs:  30 calls → 3 calls  (10x faster)
  With 40 pairs: 120 calls → 3 calls  (40x faster)

RATE LIMIT:
  Updated from 7 (Basic) to 50 (Grow plan = 55/min, 5 buffer).
"""

import time
import threading
import logging
import requests

logger = logging.getLogger(__name__)

from app.core.config import TWELVEDATA_API_KEY, CACHE_TTL_SECONDS, REFRESH_INTERVAL_SECONDS
from datetime import datetime, timezone
from app.services.ws_price_manager import get_ws_price

BASE_URL  = "https://api.twelvedata.com/time_series"
PRICE_URL = "https://api.twelvedata.com/price"

_price_cache: dict = {}
LIVE_PRICE_TTL = REFRESH_INTERVAL_SECONDS

# TwelveData Grow plan = 55 credits/minute — updated from 7 (Basic)
_rate_window_start:      float = 0.0
_rate_calls_this_minute: int   = 0
RATE_LIMIT_PER_MINUTE          = 50

INTERVAL_SECONDS = {
    "5min":   300,
    "15min":  900,
    "1h":    3600,
    "4h":   14400,
    "1day":  86400,
}

_cache: dict = {}
_cache_locks: dict[str, threading.Lock] = {}
_locks_lock      = threading.Lock()
_batch_locks: dict[str, threading.Lock] = {}
_batch_locks_lock = threading.Lock()


def _get_cache_lock(key: str) -> threading.Lock:
    with _locks_lock:
        if key not in _cache_locks:
            _cache_locks[key] = threading.Lock()
        return _cache_locks[key]


def _get_batch_lock(interval: str) -> threading.Lock:
    with _batch_locks_lock:
        if interval not in _batch_locks:
            _batch_locks[interval] = threading.Lock()
        return _batch_locks[interval]


def _next_candle_boundary(interval: str) -> float:
    duration = INTERVAL_SECONDS.get(interval)
    if not duration:
        return time.time() + CACHE_TTL_SECONDS
    epoch     = datetime.now(timezone.utc).timestamp()
    elapsed   = epoch % duration
    remaining = duration - elapsed + 2
    return epoch + remaining


def _is_cache_valid(symbol: str, interval: str, outputsize: int) -> bool:
    key = f"{symbol}_{interval}"
    if key not in _cache:
        return False
    entry = _cache[key]
    if time.time() >= entry["expires_at"]:
        return False
    return entry.get("stored_size", 0) >= outputsize


def _store_cache(symbol: str, interval: str, data: list) -> None:
    key = f"{symbol}_{interval}"
    _cache[key] = {
        "expires_at":  _next_candle_boundary(interval),
        "data":        data,
        "stored_size": len(data),
    }


INTRADAY_INTERVALS = {k for k in INTERVAL_SECONDS if k != "1day"}


def invalidate_candle_cache(symbols: list[str]) -> None:
    for symbol in symbols:
        for interval in INTRADAY_INTERVALS:
            key = f"{symbol}_{interval}"
            if key in _cache:
                _cache[key]["expires_at"] = 0
    logger.debug(f"Intraday cache invalidated for {symbols}")


def _rate_limit_wait() -> None:
    global _rate_window_start, _rate_calls_this_minute
    now = time.time()
    if now - _rate_window_start >= 60:
        _rate_window_start       = now
        _rate_calls_this_minute  = 0
    if _rate_calls_this_minute >= RATE_LIMIT_PER_MINUTE:
        wait = 60 - (now - _rate_window_start) + 1
        logger.info(f"Rate limit reached — waiting {wait:.0f}s")
        time.sleep(max(wait, 1))
        _rate_window_start       = time.time()
        _rate_calls_this_minute  = 0
    _rate_calls_this_minute += 1


def batch_warm_cache(symbols: list[str], interval: str, outputsize: int) -> None:
    """
    Fetch candle data for ALL symbols in a single TwelveData API call.
    Called by market_refresh once per interval: 3 total credits per cycle.

    Usage in market_refresh.py:
        from app.services.market_data import batch_warm_cache
        batch_warm_cache(SYMBOLS, "1h",   150)
        batch_warm_cache(SYMBOLS, "4h",   60)
        batch_warm_cache(SYMBOLS, "1day", 15)
    """
    cold = [s for s in symbols if not _is_cache_valid(s, interval, outputsize)]
    if not cold:
        logger.debug(f"Batch {interval}: all {len(symbols)} cached, skipping")
        return

    lock = _get_batch_lock(interval)
    with lock:
        cold = [s for s in symbols if not _is_cache_valid(s, interval, outputsize)]
        if not cold:
            return

        _rate_limit_wait()
        params = {
            "symbol":     ",".join(cold),
            "interval":   interval,
            "outputsize": outputsize,
            "apikey":     TWELVEDATA_API_KEY,
            "timezone":   "Europe/London",
        }

        try:
            resp = requests.get(BASE_URL, params=params, timeout=30)
            if resp.status_code != 200:
                logger.error(f"Batch HTTP {resp.status_code} for {interval}")
                return

            data = resp.json()

            if isinstance(data, dict) and data.get("code") == 429:
                logger.warning(f"429 batch {interval} — waiting 60s")
                time.sleep(61)
                _rate_limit_wait()
                resp = requests.get(BASE_URL, params=params, timeout=30)
                data = resp.json()

            if len(cold) == 1:
                if "values" in data:
                    _store_cache(cold[0], interval, data["values"])
                else:
                    logger.error(f"Batch single {cold[0]}/{interval}: {data}")
            else:
                ok = 0
                for sym in cold:
                    sym_data = data.get(sym, {})
                    if isinstance(sym_data, dict) and "values" in sym_data:
                        _store_cache(sym, interval, sym_data["values"])
                        ok += 1
                    else:
                        logger.warning(f"Batch {interval}: no data for {sym}")
                logger.info(f"Batch warm {interval}: {ok}/{len(cold)} symbols cached "
                            f"({len(cold)} symbols in 1 API call)")

        except Exception as e:
            logger.error(f"Batch fetch error {interval}: {e}", exc_info=True)


def get_time_series(symbol: str, interval: str, outputsize: int = 50) -> list:
    """
    Fetch candle data for a single symbol.
    After batch_warm_cache() runs, this is always a fast cache hit for forex.
    For commodity symbols (not batch-warmed) this falls through to live fetch.
    """
    key = f"{symbol}_{interval}"

    if _is_cache_valid(symbol, interval, outputsize):
        return _cache[key]["data"][:outputsize]

    lock = _get_cache_lock(key)
    with lock:
        if _is_cache_valid(symbol, interval, outputsize):
            return _cache[key]["data"][:outputsize]

        _rate_limit_wait()
        params = {
            "symbol":     symbol,
            "interval":   interval,
            "outputsize": outputsize,
            "apikey":     TWELVEDATA_API_KEY,
            "timezone":   "Europe/London",
        }
        response = requests.get(BASE_URL, params=params, timeout=20)
        if response.status_code != 200:
            raise Exception(f"TwelveData HTTP {response.status_code} for {symbol}/{interval}")

        data = response.json()

        if isinstance(data, dict) and data.get("code") == 429:
            logger.warning(f"429 for {symbol}/{interval} — waiting 60s")
            time.sleep(61)
            _rate_limit_wait()
            response = requests.get(BASE_URL, params=params, timeout=20)
            data = response.json()

        if "values" not in data:
            raise Exception(f"TwelveData error {symbol}/{interval}: {data}")

        _store_cache(symbol, interval, data["values"])
        return data["values"]


def refresh_live_prices(symbols: list[str]) -> None:
    from app.services.ws_price_manager import get_ws_subscribed_symbols
    ws_symbols = set(get_ws_subscribed_symbols())
    now = time.time()
    stale = [
        s for s in symbols
        if s not in ws_symbols
        and (s not in _price_cache or now >= _price_cache[s]["expires_at"])
    ]
    if not stale:
        return
    try:
        resp = requests.get(
            PRICE_URL,
            params={"symbol": ",".join(stale), "apikey": TWELVEDATA_API_KEY},
            timeout=8,
        )
        if resp.status_code != 200:
            return
        data = resp.json()
        if "price" in data and len(stale) == 1:
            price = float(data["price"])
            if price > 0:
                _price_cache[stale[0]] = {"price": price, "expires_at": now + LIVE_PRICE_TTL}
        else:
            for symbol in stale:
                entry = data.get(symbol, {})
                if isinstance(entry, dict) and "price" in entry:
                    price = float(entry["price"])
                    if price > 0:
                        _price_cache[symbol] = {"price": price, "expires_at": now + LIVE_PRICE_TTL}
    except Exception:
        pass


def get_live_price(symbol: str) -> float | None:
    ws_price = get_ws_price(symbol)
    if ws_price is not None:
        return ws_price
    now    = time.time()
    cached = _price_cache.get(symbol)
    if cached and now < cached["expires_at"]:
        return cached["price"]
    return None