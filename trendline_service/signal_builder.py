"""
trendline_service/signal_builder.py
-------------------------------------
Enriches raw TrendlineBreak events into full TrendlineSignal objects.

Applies:
  - H4 EMA50 trend filter (break must align with higher TF bias)
  - Session filter (London / New York only by default)
  - ATR-based SL/TP calculation
  - Confidence scoring (0.0 – 1.0)

All filters are individually configurable — pass None to disable.
"""

from __future__ import annotations
from datetime import datetime, timezone
from typing import Sequence, Optional
from .models import (
    Candle, TrendlineBreak, TrendlineSignal,
    SignalDirection, BreakType,
)


# Session windows in UTC hours (start_hour, end_hour)
SESSION_WINDOWS = {
    "london":   (7,  12),
    "new_york": (13, 17),
    "asia":     (0,   6),
}


class SignalBuilder:
    def __init__(
        self,
        atr_sl_multiplier:  float         = 1.5,
        atr_tp_multiplier:  float         = 3.0,   # gives 1:2 RR
        allowed_sessions:   list[str]     = None,   # None = all sessions
        require_trend_align: bool         = True,   # enforce H4 EMA50 direction
        min_rr:             float         = 1.5,    # discard signals below this RR
    ):
        self.atr_sl_multiplier   = atr_sl_multiplier
        self.atr_tp_multiplier   = atr_tp_multiplier
        self.allowed_sessions    = allowed_sessions or ["london", "new_york"]
        self.require_trend_align = require_trend_align
        self.min_rr              = min_rr

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build(
        self,
        symbol:    str,
        timeframe: str,
        brk:       TrendlineBreak,
        candles:   Sequence[Candle],
        h4_ema50:  Optional[float] = None,
        atr:       Optional[float] = None,
    ) -> Optional[TrendlineSignal]:
        """
        Convert a TrendlineBreak into a TrendlineSignal.
        Returns None if the signal fails any filter.
        """
        entry_candle = brk.retest_candle if brk.retest_candle else brk.break_candle
        entry_price  = entry_candle.close

        # --- Session filter ---
        session = self._get_session(entry_candle.timestamp)
        if self.allowed_sessions and session not in self.allowed_sessions:
            return None

        # --- Trend alignment filter ---
        trend_aligned = True
        if h4_ema50 is not None and self.require_trend_align:
            if brk.signal_direction == SignalDirection.BUY  and entry_price < h4_ema50:
                trend_aligned = False
            if brk.signal_direction == SignalDirection.SELL and entry_price > h4_ema50:
                trend_aligned = False
            if not trend_aligned:
                return None

        # --- ATR / SL / TP ---
        atr_value = atr if atr else self._calculate_atr(candles, period=14)
        sl, tp    = self._calculate_sl_tp(brk.signal_direction, entry_price, atr_value)
        rr        = abs(tp - entry_price) / abs(sl - entry_price) if sl != entry_price else 0.0

        if rr < self.min_rr:
            return None

        # --- Confidence score ---
        confidence, reasons = self._score_signal(brk, session, trend_aligned, h4_ema50, rr)

        return TrendlineSignal(
            symbol=symbol,
            timeframe=timeframe,
            direction=brk.signal_direction,
            entry_price=entry_price,
            stop_loss=sl,
            take_profit=tp,
            risk_reward=round(rr, 2),
            break_info=brk,
            session=session,
            h4_ema50=h4_ema50,
            trend_aligned=trend_aligned,
            confidence=confidence,
            reasons=reasons,
            timestamp=entry_candle.timestamp,
        )

    def build_many(
        self,
        symbol:    str,
        timeframe: str,
        breaks:    list[TrendlineBreak],
        candles:   Sequence[Candle],
        h4_ema50:  Optional[float] = None,
        atr:       Optional[float] = None,
    ) -> list[TrendlineSignal]:
        """Build signals from a list of breaks, filtering out None results."""
        signals = []
        for brk in breaks:
            sig = self.build(symbol, timeframe, brk, candles, h4_ema50, atr)
            if sig:
                signals.append(sig)
        return signals

    # ------------------------------------------------------------------
    # Calculations
    # ------------------------------------------------------------------

    def _calculate_sl_tp(
        self,
        direction:   SignalDirection,
        entry_price: float,
        atr:         float,
    ) -> tuple[float, float]:
        sl_dist = atr * self.atr_sl_multiplier
        tp_dist = atr * self.atr_tp_multiplier

        if direction == SignalDirection.BUY:
            return entry_price - sl_dist, entry_price + tp_dist
        else:
            return entry_price + sl_dist, entry_price - tp_dist

    @staticmethod
    def _calculate_atr(candles: Sequence[Candle], period: int = 14) -> float:
        """Simple ATR calculation from candle list."""
        if len(candles) < period + 1:
            # Fallback: rough estimate from last candle range
            if candles:
                return (candles[-1].high - candles[-1].low) * 2
            return 0.001

        trs = []
        candle_list = list(candles)
        for i in range(1, len(candle_list)):
            c    = candle_list[i]
            prev = candle_list[i - 1]
            tr   = max(
                c.high - c.low,
                abs(c.high - prev.close),
                abs(c.low  - prev.close),
            )
            trs.append(tr)

        recent_trs = trs[-period:]
        return sum(recent_trs) / len(recent_trs)

    @staticmethod
    def _get_session(ts: datetime) -> str:
        """Determine which trading session a timestamp falls in (UTC)."""
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        hour = ts.astimezone(timezone.utc).hour

        for name, (start, end) in SESSION_WINDOWS.items():
            if start <= hour < end:
                return name
        return "off"

    # ------------------------------------------------------------------
    # Confidence scoring
    # ------------------------------------------------------------------

    def _score_signal(
        self,
        brk:           TrendlineBreak,
        session:       str,
        trend_aligned: bool,
        h4_ema50:      Optional[float],
        rr:            float,
    ) -> tuple[float, list[str]]:
        score   = 0.0
        reasons = []

        # Retest = higher quality entry
        if brk.break_type == BreakType.RETEST:
            score += 0.25
            reasons.append("retest_confirmed")
        else:
            score += 0.10
            reasons.append("immediate_break")

        # Session quality
        if session == "london":
            score += 0.20
            reasons.append("london_session")
        elif session == "new_york":
            score += 0.20
            reasons.append("new_york_session")
        else:
            score += 0.05

        # Trend alignment with H4 EMA50
        if trend_aligned and h4_ema50 is not None:
            score += 0.25
            reasons.append("h4_ema50_aligned")

        # Multiple touches on the trendline = more reliable
        touches = brk.trendline.touches
        if touches >= 3:
            score += 0.15
            reasons.append(f"trendline_{touches}_touches")
        elif touches == 2:
            score += 0.05
            reasons.append("trendline_2_touches")

        # RR quality
        if rr >= 2.5:
            score += 0.15
            reasons.append(f"rr_{round(rr, 1)}")
        elif rr >= 2.0:
            score += 0.10
            reasons.append(f"rr_{round(rr, 1)}")

        reasons.append("trendline_break")
        return min(round(score, 2), 1.0), reasons
