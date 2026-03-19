"""
trendline_service/swing_detector.py
------------------------------------
Detects swing highs and swing lows from a list of Candle objects.

Algorithm:
  A bar at index i is a swing high if its high is strictly greater than
  the highs of all bars within `lookback` bars either side.
  Same logic inverted for swing lows.

Handles edge cases:
  - Flat tops / equal highs (configurable — strict or non-strict)
  - Minimum price distance between swings (filters noise)
  - Minimum bar distance between consecutive swings
"""

from __future__ import annotations
from typing import Sequence
from .models import Candle, SwingPoint, TrendDirection


class SwingDetector:
    def __init__(
        self,
        lookback:      int   = 3,
        min_bar_gap:   int   = 2,    # min bars between consecutive swings
        min_pip_gap:   float = 0.0,  # min price distance between swings (0 = off)
        strict:        bool  = True, # True = must be strictly greater (no equal highs)
    ):
        """
        Parameters
        ----------
        lookback    : bars each side to check — increase on higher TFs (H4 → 5)
        min_bar_gap : prevents two swings being detected on adjacent bars
        min_pip_gap : useful for filtering low-volatility noise (e.g. 0.0005 on EURUSD)
        strict      : if False, allows equal highs/lows to qualify as swings
        """
        self.lookback    = lookback
        self.min_bar_gap = min_bar_gap
        self.min_pip_gap = min_pip_gap
        self.strict      = strict

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_swing_highs(self, candles: Sequence[Candle]) -> list[SwingPoint]:
        """Return all swing highs in candle list, oldest first."""
        swings: list[SwingPoint] = []
        n = len(candles)

        for i in range(self.lookback, n - self.lookback):
            if self._is_swing_high(candles, i, n):
                # Enforce minimum bar gap from previous swing
                if swings and (i - swings[-1].index) < self.min_bar_gap:
                    # Keep the higher one
                    if candles[i].high > swings[-1].price:
                        swings[-1] = self._make_point(candles[i], TrendDirection.DOWN)
                    continue

                # Enforce minimum pip gap from previous swing
                if swings and abs(candles[i].high - swings[-1].price) < self.min_pip_gap:
                    continue

                swings.append(self._make_point(candles[i], TrendDirection.DOWN))

        return swings

    def get_swing_lows(self, candles: Sequence[Candle]) -> list[SwingPoint]:
        """Return all swing lows in candle list, oldest first."""
        swings: list[SwingPoint] = []
        n = len(candles)

        for i in range(self.lookback, n - self.lookback):
            if self._is_swing_low(candles, i, n):
                if swings and (i - swings[-1].index) < self.min_bar_gap:
                    if candles[i].low < swings[-1].price:
                        swings[-1] = self._make_point(candles[i], TrendDirection.UP)
                    continue

                if swings and abs(candles[i].low - swings[-1].price) < self.min_pip_gap:
                    continue

                swings.append(self._make_point(candles[i], TrendDirection.UP))

        return swings

    def get_all_swings(
        self, candles: Sequence[Candle]
    ) -> tuple[list[SwingPoint], list[SwingPoint]]:
        """Return (swing_highs, swing_lows) in one call."""
        return self.get_swing_highs(candles), self.get_swing_lows(candles)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _is_swing_high(self, candles: Sequence[Candle], i: int, n: int) -> bool:
        pivot = candles[i].high
        for j in range(1, self.lookback + 1):
            left  = candles[i - j].high
            right = candles[i + j].high
            if self.strict:
                if left >= pivot or right >= pivot:
                    return False
            else:
                if left > pivot or right > pivot:
                    return False
        return True

    def _is_swing_low(self, candles: Sequence[Candle], i: int, n: int) -> bool:
        pivot = candles[i].low
        for j in range(1, self.lookback + 1):
            left  = candles[i - j].low
            right = candles[i + j].low
            if self.strict:
                if left <= pivot or right <= pivot:
                    return False
            else:
                if left < pivot or right < pivot:
                    return False
        return True

    @staticmethod
    def _make_point(candle: Candle, direction: TrendDirection) -> SwingPoint:
        price = candle.high if direction == TrendDirection.DOWN else candle.low
        return SwingPoint(
            index=candle.index,
            timestamp=candle.timestamp,
            price=price,
            direction=direction,
        )
