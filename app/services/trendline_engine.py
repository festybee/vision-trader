"""
app/services/trendline_engine.py
---------------------------------
Adapter that connects trendline_service into VisionTrader.

Uses the EXISTING get_time_series cache — zero extra API calls.
Candle data is already in memory from the background refresh task.

Returns a dict that is safe to inject into get_pair_state() and
generate_trader_guidance() without breaking any existing logic.

Output shape (always):
{
    "signal":        "BUY" | "SELL" | None,
    "break_type":    "immediate" | "retest" | None,
    "tl_direction":  "up" | "down" | None,    ← which trendline was broken
    "entry":         float | None,
    "stop_loss":     float | None,
    "take_profit":   float | None,
    "risk_reward":   float | None,
    "confidence":    float | None,            ← 0.0–1.0
    "touches":       int | None,              ← how many swings respected the line
    "session":       str | None,
    "reasons":       list[str],
    "available":     bool                     ← False if no signal or error
}
"""

from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Optional

from app.services.market_data import get_time_series

logger = logging.getLogger(__name__)

# ── Lazy import trendline_service ─────────────────────────────────────────────
# Keeps startup clean — only loaded when trendline analysis is actually called.
try:
    from trendline_service import TrendlineService, TwelveDataAdapter
    _SERVICE_AVAILABLE = True
except ImportError:
    logger.warning("trendline_service not installed — trendline signals disabled")
    _SERVICE_AVAILABLE = False


# ── Shared service instance — created once, reused across all pairs ───────────
_svc: Optional["TrendlineService"] = None

def _get_service() -> Optional["TrendlineService"]:
    global _svc
    if not _SERVICE_AVAILABLE:
        return None
    if _svc is None:
        from trendline_service import TrendlineService
        _svc = TrendlineService(
            swing_lookback     = 3,
            min_touches        = 2,
            touch_tolerance    = 0.0003,
            min_angle_deg      = 5.0,       # real H1 trendlines are steeper than 5°
            break_buffer       = 0.0002,
            retest_tolerance   = 0.0005,
            retest_window      = 10,
            atr_sl_multiplier  = 1.5,
            atr_tp_multiplier  = 3.0,
            allowed_sessions   = ["london", "new_york"],
            require_trend_align= True,
            min_rr             = 1.5,
        )
    return _svc


# ── Null result — returned when no signal or on error ─────────────────────────
# sweep_confirms / conflict are set by market_state_engine.py AFTER
# trade_bias is resolved — only that layer knows whether the liquidity
# sweep agreed with the trendline direction.
_NULL = {
    "signal":         None,
    "break_type":     None,
    "tl_direction":   None,
    "entry":          None,
    "stop_loss":      None,
    "take_profit":    None,
    "risk_reward":    None,
    "confidence":     None,
    "touches":        None,
    "session":        None,
    "reasons":        [],
    "available":      False,
    "sweep_confirms": False,  # True when liquidity bias matches trendline direction
    "conflict":       False,  # True when they oppose each other
}


def get_trendline_signal(symbol: str, timeframe: str = "1h") -> dict:
    """
    Run trendline break detection for a symbol on the given timeframe.

    Uses candle data already cached by get_time_series — no extra API calls.
    H4 data is fetched from the same cache for EMA50 filter.

    Args:
        symbol    : e.g. "GBP/USD"
        timeframe : TwelveData interval string, default "1h"

    Returns:
        dict matching the shape above — always safe to unpack in callers.
    """
    svc = _get_service()
    if not svc:
        return {**_NULL}

    try:
        # ── Pull from existing VisionTrader cache ─────────────────────
        # get_time_series returns list of raw TwelveData dicts (newest first)
        # We wrap them in the adapter format trendline_service expects.
        raw_h1 = get_time_series(symbol, timeframe, outputsize=150)
        raw_h4 = get_time_series(symbol, "4h",      outputsize=60)

        if not raw_h1 or len(raw_h1) < 20:
            return {**_NULL}

        # TwelveDataAdapter expects {"values": [...]} — wrap the raw list
        h1_candles = TwelveDataAdapter.from_api_response({"values": raw_h1})
        h4_candles = TwelveDataAdapter.from_api_response({"values": raw_h4})

        h4_ema50 = TwelveDataAdapter.ema(h4_candles, period=50) if h4_candles else None
        atr      = TwelveDataAdapter.atr(h1_candles, period=14)

        # ── Run pipeline — live_only=True fires only on latest bar ────
        signals = svc.process(
            symbol    = symbol,
            timeframe = timeframe,
            candles   = h1_candles,
            h4_ema50  = h4_ema50,
            atr       = atr,
            live_only = True,
        )

        if not signals:
            return {**_NULL}

        # Take highest-confidence signal if multiple fire on same bar
        best = max(signals, key=lambda s: s.confidence)

        return {
            "signal":         best.direction.value,
            "break_type":     best.break_info.break_type.value,
            "tl_direction":   best.break_info.trendline.direction.value,
            "entry":          round(best.entry_price, 5),
            "stop_loss":      round(best.stop_loss,   5),
            "take_profit":    round(best.take_profit, 5),
            "risk_reward":    best.risk_reward,
            "confidence":     best.confidence,
            "touches":        best.break_info.trendline.touches,
            "session":        best.session,
            "reasons":        best.reasons,
            "available":      True,
            "sweep_confirms": False,  # populated by market_state_engine
            "conflict":       False,  # populated by market_state_engine
        }

    except Exception as e:
        logger.warning(f"Trendline engine error for {symbol}: {e}", exc_info=True)
        return {**_NULL}