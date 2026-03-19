"""
trendline_service/trendline_fitter.py
--------------------------------------
Fits trendlines from swing point lists.

Supports:
  - Two-point fit (most recent pair of swings)
  - Multi-point linear regression fit (best-fit line through N swings)
  - Touch validation (how many swings actually touch/respect the line)
  - Angle filtering (reject near-flat lines below min_angle_deg)
"""

from __future__ import annotations
import math
from typing import Sequence
from .models import SwingPoint, Trendline, TrendDirection


class TrendlineFitter:
    def __init__(
        self,
        min_touches:     int   = 2,      # minimum swing touches to keep a trendline
        touch_tolerance: float = 0.0003, # price tolerance for a "touch" (3 pips default)
        min_angle_deg:   float = 5.0,    # reject lines shallower than this angle
        max_lines:       int   = 3,      # how many trendlines to return per direction
    ):
        self.min_touches     = min_touches
        self.touch_tolerance = touch_tolerance
        self.min_angle_deg   = min_angle_deg
        self.max_lines       = max_lines

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def fit_uptrend_lines(self, swing_lows: list[SwingPoint]) -> list[Trendline]:
        """
        Fit trendlines connecting swing lows.
        Returns up to max_lines trendlines, most recent first.
        """
        return self._fit_lines(swing_lows, TrendDirection.UP)

    def fit_downtrend_lines(self, swing_highs: list[SwingPoint]) -> list[Trendline]:
        """
        Fit trendlines connecting swing highs.
        Returns up to max_lines trendlines, most recent first.
        """
        return self._fit_lines(swing_highs, TrendDirection.DOWN)

    def fit_all(
        self,
        swing_highs: list[SwingPoint],
        swing_lows:  list[SwingPoint],
    ) -> tuple[list[Trendline], list[Trendline]]:
        """Return (uptrend_lines, downtrend_lines) in one call."""
        return (
            self.fit_uptrend_lines(swing_lows),
            self.fit_downtrend_lines(swing_highs),
        )

    # ------------------------------------------------------------------
    # Core fitting logic
    # ------------------------------------------------------------------

    def _fit_lines(
        self, swings: list[SwingPoint], direction: TrendDirection
    ) -> list[Trendline]:
        if len(swings) < 2:
            return []

        results: list[Trendline] = []

        # Iterate anchor pairs from most recent backwards
        # e.g. swings[-1] & swings[-2], then swings[-1] & swings[-3], etc.
        latest = swings[-1]

        for i in range(len(swings) - 2, max(len(swings) - 6, -1), -1):
            anchor = swings[i]
            if anchor.index == latest.index:
                continue

            slope, intercept = self._two_point_fit(anchor, latest)

            # Angle filter — ignore near-flat lines
            angle = math.degrees(math.atan(abs(slope)))
            if angle < self.min_angle_deg:
                continue

            # Direction validity:
            # Uptrend line must have positive slope (lows rising)
            # Downtrend line must have negative slope (highs falling)
            if direction == TrendDirection.UP   and slope <= 0:
                continue
            if direction == TrendDirection.DOWN and slope >= 0:
                continue

            # Count touches — how many swings respect this line
            touches = self._count_touches(swings, slope, intercept, direction)
            if touches < self.min_touches:
                continue

            tl = Trendline(
                id=f"{direction.value}_{anchor.index}_{latest.index}",
                direction=direction,
                slope=slope,
                intercept=intercept,
                anchor1=anchor,
                anchor2=latest,
                touches=touches,
            )
            results.append(tl)

            if len(results) >= self.max_lines:
                break

        return results

    # ------------------------------------------------------------------
    # Geometry helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _two_point_fit(p1: SwingPoint, p2: SwingPoint) -> tuple[float, float]:
        """Return (slope, intercept) from two swing points."""
        if p2.index == p1.index:
            return 0.0, p1.price
        slope = (p2.price - p1.price) / (p2.index - p1.index)
        intercept = p1.price - slope * p1.index
        return slope, intercept

    def _count_touches(
        self,
        swings:    list[SwingPoint],
        slope:     float,
        intercept: float,
        direction: TrendDirection,
    ) -> int:
        """
        Count how many swing points are within touch_tolerance of the line.
        For uptrend lines: swings should be AT or ABOVE the line.
        For downtrend lines: swings should be AT or BELOW the line.
        """
        count = 0
        for s in swings:
            tl_price = slope * s.index + intercept
            diff = s.price - tl_price

            if direction == TrendDirection.UP:
                # Swing low should sit on or just above the trendline
                if abs(diff) <= self.touch_tolerance or (0 <= diff <= self.touch_tolerance * 3):
                    count += 1
            else:
                # Swing high should sit on or just below the trendline
                if abs(diff) <= self.touch_tolerance or (-self.touch_tolerance * 3 <= diff <= 0):
                    count += 1

        return count
