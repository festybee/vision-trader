"""
market_refresh.py
─────────────────────────────────────────────────────────────────────────────
Background task that proactively refreshes all market data on a schedule
aligned to clean clock boundaries.

Behaviour on startup:
    Server starts at 10:47 → calculates seconds to 11:00 → sleeps → fires at
    11:00 → then fires at 11:15, 11:30, 11:45, 12:00 ...
    (boundaries based on REFRESH_INTERVAL_SECONDS)

Each fire:
    1. Invalidates candle cache for all symbols
    2. Pre-fetches fresh candles + live prices (populates cache)
    3. Runs market state engine for each symbol
    4. Fires alert engine + trade log engine

This means:
    - Alerts fire regardless of whether any user is on the dashboard
    - Frontend polls always hit warm cache — zero extra API credits
    - Change REFRESH_INTERVAL_SECONDS in config.py → everything adjusts
"""

import asyncio
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import (
    SYMBOLS, COMMODITY_SYMBOLS, COMMODITIES_ENABLED,
    REFRESH_INTERVAL_SECONDS,
)
from app.database import SessionLocal
from app.services.market_data import refresh_live_prices, invalidate_candle_cache, batch_warm_cache
from app.services.market_state_engine import get_pair_state
from app.services.alert_engine import process_alerts
from app.services.trade_log_engine import log_trade_signal, check_pending_outcomes

logger = logging.getLogger(__name__)


def _seconds_to_next_boundary() -> float:
    """
    Calculate seconds until the next clean clock boundary for
    REFRESH_INTERVAL_SECONDS.

    e.g. REFRESH_INTERVAL_SECONDS=900 (15 min):
        boundaries are :00, :15, :30, :45 past each hour.
        called at 10:47:23 → next boundary is 11:00:00 → returns 732.37s

    Always returns at least 1 second to prevent an immediate tight loop.
    """
    now = datetime.now(timezone.utc)
    seconds_past_hour = now.minute * 60 + now.second + now.microsecond / 1_000_000
    interval = REFRESH_INTERVAL_SECONDS

    next_boundary = math.ceil(seconds_past_hour / interval) * interval
    sleep_secs = next_boundary - seconds_past_hour

    # Exactly on a boundary → sleep a full interval
    if sleep_secs < 1:
        sleep_secs = interval

    return sleep_secs


def _is_market_open() -> bool:
    """
    Forex market is closed Saturday 22:00 UTC through Sunday 22:00 UTC.
    Returns False during that window — skips all API calls.
    """
    now = datetime.now(timezone.utc)
    weekday = now.weekday()  # 0=Mon … 5=Sat, 6=Sun
    hour = now.hour

    if weekday == 5:  # Saturday — fully closed all day
        return False
    if weekday == 6 and hour < 22:  # Sunday before 22:00 UTC
        return False
    return True


def _run_full_refresh() -> None:
    """
    Synchronous full refresh — runs in asyncio.to_thread so it never
    blocks the event loop.

    Steps:
        1. Gate: skip entirely if market is closed (weekend)
        2. Refresh live prices (REST, non-WS symbols)
        3. Run market state engine → populates fresh candle cache
        4. Fire alert engine + trade log engine per symbol
    """
    if not _is_market_open():
        logger.info("Market closed (weekend) — skipping refresh cycle")
        return

    all_symbols = list(SYMBOLS)
    if COMMODITIES_ENABLED:
        all_symbols += list(COMMODITY_SYMBOLS)

    logger.info(f"Background refresh firing for {len(all_symbols)} symbols: {all_symbols}")

    # ── Step 1: Batch warm candle cache (3 API credits for ALL pairs) ──────────
    # All symbols fetched in 3 calls (1 per interval) instead of pairs×3 calls.
    # After this block every get_time_series() in Step 2 is a fast cache hit.
    try:
        batch_warm_cache(list(SYMBOLS), "1h",   150)
        batch_warm_cache(list(SYMBOLS), "4h",    60)
        batch_warm_cache(list(SYMBOLS), "1day",  15)
        logger.info(f"Batch warm done — 3 credits for {len(SYMBOLS)} pairs")
    except Exception as e:
        logger.error(f"Batch warm failed: {e}", exc_info=True)

    # ── Step 2: Refresh live prices (1 batched call) ──────────────────────────
    refresh_live_prices(all_symbols)

    # ── Step 3: Run all engines in parallel — cache is warm so no API calls ───
    states: dict = {}

    def _fetch_state(sym: str) -> tuple[str, dict]:
        return sym, get_pair_state(sym)

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(_fetch_state, sym): sym for sym in SYMBOLS}
        for future in as_completed(futures):
            sym = futures[future]
            try:
                _sym, state = future.result()
                states[_sym] = state
            except Exception as e:
                logger.error(f"State engine error for {sym}: {e}", exc_info=True)

    # ── Step 4: Alerts + trade log (needs DB, run sequentially) ──────────────
    db: Session = SessionLocal()
    try:
        for symbol, state in states.items():
            try:
                process_alerts(db, symbol, state)
                log_trade_signal(db, symbol, state)
                price = state.get("price", {}).get("close")
                if price:
                    check_pending_outcomes(db, symbol, float(price))
            except Exception as e:
                logger.error(f"Alert/log error for {symbol}: {e}", exc_info=True)
    finally:
        db.close()

    logger.info("Background refresh complete")


async def run_market_refresh() -> None:
    """
    Async entry point — started as a background task in main.py lifespan.

    Pattern:
        startup at 10:47 → sleep 13 min → fire 11:00
        → sleep to 11:15 → fire
        → sleep to 11:30 → fire  ...

    Each sleep recalculates the next boundary so the schedule never drifts
    and always self-corrects after a crash/restart.
    """
    # Calculate the next boundary BEFORE the warm-up fires so the clock
    # reference is taken at startup time, not after the refresh completes.
    # This means even if the warm-up takes 30s, we sleep to the correct
    # boundary and all subsequent fires land on :00/:15/:30/:45.
    sleep_secs = _seconds_to_next_boundary()

    logger.info(
        f"Market refresh task started — warming cache immediately, "
        f"then sleeping {sleep_secs:.0f}s to next clean boundary "
        f"(REFRESH_INTERVAL_SECONDS={REFRESH_INTERVAL_SECONDS})"
    )

    # ── Warm-up: fire immediately on startup so cache is never empty ──
    try:
        await asyncio.to_thread(_run_full_refresh)
    except Exception as e:
        logger.error(f"Market refresh warm-up error: {e}", exc_info=True)

    # ── Then sleep to the boundary calculated at startup time ─────────
    # We do NOT recalculate sleep_secs here — we use the value captured
    # before the warm-up so the schedule stays pinned to the clock boundary.
    while True:
        await asyncio.sleep(sleep_secs)

        try:
            await asyncio.to_thread(_run_full_refresh)
        except Exception as e:
            logger.error(f"Market refresh task unhandled error: {e}", exc_info=True)

        # Recalculate from current time after each scheduled fire
        # This self-corrects after slow API responses or delays
        sleep_secs = _seconds_to_next_boundary()
        logger.debug(f"Next market refresh in {sleep_secs:.0f}s")