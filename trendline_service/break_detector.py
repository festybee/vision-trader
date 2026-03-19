"""
trendline_service/break_detector.py
-------------------------------------
Detects trendline breaks and retests from a stream of candles.

Break rules:
  - Candle must CLOSE beyond the trendline (not just wick through)
  - Close must exceed the line by at least `buffer` (avoids false triggers)
  - Break is only valid AFTER anchor2 (no look-back breaks)

Retest rules:
  - After a break, price returns to within `retest_tolerance` of the
    trendline level at the break bar
  - Retest must occur within `retest_window` candles of the break
  - Retest candle must not close back through to the original side
    (confirms the line has flipped from S→R or R→S)
"""

from __future__ import annotations
from typing import Sequence
from .models import (
    Candle, Trendline, TrendlineBreak,
    TrendDirection, SignalDirection, BreakType,
)


class BreakDetector:
    def __init__(
        self,
        buffer:            float = 0.0002,  # min close beyond line to confirm break
        retest_tolerance:  float = 0.0005,  # how close price must return for retest
        retest_window:     int   = 10,      # max candles after break to look for retest
    ):
        self.buffer           = buffer
        self.retest_tolerance = retest_tolerance
        self.retest_window    = retest_window

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def scan(
        self,
        candles:    Sequence[Candle],
        trendlines: list[Trendline],
    ) -> list[TrendlineBreak]:
        """
        Scan all candles against all trendlines.
        Returns a list of confirmed breaks (with retests where found).
        Only scans candles AFTER each trendline's anchor2 index.
        """
        all_breaks: list[TrendlineBreak] = []

        for tl in trendlines:
            breaks = self._scan_trendline(candles, tl)
            all_breaks.extend(breaks)

        # Sort by break candle time ascending
        all_breaks.sort(key=lambda b: b.break_candle.timestamp)
        return all_breaks

    def scan_latest(
        self,
        candles:    Sequence[Candle],
        trendlines: list[Trendline],
    ) -> list[TrendlineBreak]:
        """
        Like scan() but only returns breaks on the most recent candle.
        Use this for live signal generation (called on each new bar).
        """
        if not candles:
            return []

        latest_index = candles[-1].index
        all_breaks = self.scan(candles, trendlines)
        return [b for b in all_breaks if b.break_candle.index == latest_index]

    # ------------------------------------------------------------------
    # Per-trendline scanning
    # ------------------------------------------------------------------

    def _scan_trendline(
        self, candles: Sequence[Candle], tl: Trendline
    ) -> list[TrendlineBreak]:
        results: list[TrendlineBreak] = []
        break_found = False
        break_obj: TrendlineBreak | None = None

        # Only look at candles after the second anchor
        start_index = tl.anchor2.index + 1

        for candle in candles:
            if candle.index < start_index:
                continue

            tl_price = tl.price_at(candle.index)

            if not break_found:
                brk = self._check_break(candle, tl, tl_price)
                if brk:
                    break_found = True
                    break_obj   = brk
                    results.append(brk)
                    tl.is_broken    = True
                    tl.broken_at    = candle.timestamp
                    tl.broken_index = candle.index

            else:
                # Look for retest within window
                bars_since_break = candle.index - break_obj.break_candle.index
                if bars_since_break > self.retest_window:
                    break  # window expired

                retest = self._check_retest(candle, break_obj, tl_price)
                if retest:
                    retest_break = TrendlineBreak(
                        trendline=tl,
                        signal_direction=break_obj.signal_direction,
                        break_candle=break_obj.break_candle,
                        tl_price_at_break=break_obj.tl_price_at_break,
                        break_type=BreakType.RETEST,
                        retest_candle=candle,
                    )
                    results.append(retest_break)
                    break  # one retest per break

        return results

    # ------------------------------------------------------------------
    # Individual candle checks
    # ------------------------------------------------------------------

    def _check_break(
        self, candle: Candle, tl: Trendline, tl_price: float
    ) -> TrendlineBreak | None:

        if tl.direction == TrendDirection.UP:
            # Break of uptrend line = bearish SELL signal
            if candle.close < tl_price - self.buffer:
                return TrendlineBreak(
                    trendline=tl,
                    signal_direction=SignalDirection.SELL,
                    break_candle=candle,
                    tl_price_at_break=tl_price,
                    break_type=BreakType.IMMEDIATE,
                )

        elif tl.direction == TrendDirection.DOWN:
            # Break of downtrend line = bullish BUY signal
            if candle.close > tl_price + self.buffer:
                return TrendlineBreak(
                    trendline=tl,
                    signal_direction=SignalDirection.BUY,
                    break_candle=candle,
                    tl_price_at_break=tl_price,
                    break_type=BreakType.IMMEDIATE,
                )

        return None

    def _check_retest(
        self,
        candle:     Candle,
        break_obj:  TrendlineBreak,
        tl_price:   float,
    ) -> bool:
        """
        Price has returned to within retest_tolerance of the break trendline level.
        For SELL breaks: high touches back up to old uptrend line (now resistance).
        For BUY breaks:  low touches back down to old downtrend line (now support).
        """
        tl_level = break_obj.tl_price_at_break

        if break_obj.signal_direction == SignalDirection.SELL:
            # Retest = high came back up to the broken uptrend line
            touched = candle.high >= tl_level - self.retest_tolerance
            # But candle must not close back above it (would invalidate break)
            not_invalidated = candle.close < tl_level + self.retest_tolerance
            return touched and not_invalidated

        elif break_obj.signal_direction == SignalDirection.BUY:
            # Retest = low came back down to the broken downtrend line
            touched = candle.low <= tl_level + self.retest_tolerance
            not_invalidated = candle.close > tl_level - self.retest_tolerance
            return touched and not_invalidated

        return False
