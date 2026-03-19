"""
tests/test_trendline_service.py
--------------------------------
Unit tests for all trendline_service components.
Run with: pytest tests/test_trendline_service.py -v
"""

from __future__ import annotations
import pytest
from datetime import datetime, timezone, timedelta

# Adjust import path if running from project root
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from trendline_service import (
    TrendlineService, TwelveDataAdapter,
    Candle, TrendDirection, SignalDirection, BreakType,
)
from trendline_service.swing_detector   import SwingDetector
from trendline_service.trendline_fitter import TrendlineFitter
from trendline_service.break_detector   import BreakDetector
from trendline_service.signal_builder   import SignalBuilder


# ------------------------------------------------------------------
# Fixtures
# ------------------------------------------------------------------

def make_candle(index: int, o: float, h: float, l: float, c: float) -> Candle:
    ts = datetime(2024, 1, 1, 9, 0, tzinfo=timezone.utc) + timedelta(hours=index)
    return Candle(index=index, timestamp=ts, open=o, high=h, low=l, close=c)


def rising_candles(n: int = 50, base: float = 1.1000, step: float = 0.0002) -> list[Candle]:
    """
    Uptrending candles with realistic swing structure.
    Step is small (0.0002) so swing dips/spikes dominate over the trend drift.
    Phase 0 every 5 bars = swing low. Phase 2 = swing high.
    """
    candles = []
    for i in range(n):
        trend_price = base + i * step
        phase = i % 5
        if phase == 0:
            o = trend_price + 0.0005
            h = trend_price + 0.0015
            l = trend_price - 0.0020   # deep dip → swing low
            c = trend_price + 0.0010
        elif phase == 2:
            o = trend_price + 0.0005
            h = trend_price + 0.0025   # tall spike → swing high
            l = trend_price - 0.0003
            c = trend_price + 0.0008
        else:
            o = trend_price
            h = trend_price + 0.0010
            l = trend_price - 0.0005
            c = trend_price + 0.0007
        candles.append(make_candle(i, o, h, l, c))
    return candles


def falling_candles(n: int = 50, base: float = 1.1500, step: float = 0.0002) -> list[Candle]:
    """
    Downtrending candles with realistic swing structure.
    Phase 0 every 5 bars = swing high. Phase 2 = swing low.
    """
    candles = []
    for i in range(n):
        trend_price = base - i * step
        phase = i % 5
        if phase == 0:
            o = trend_price - 0.0005
            h = trend_price + 0.0020   # spike up → swing high
            l = trend_price - 0.0010
            c = trend_price - 0.0008
        elif phase == 2:
            o = trend_price - 0.0005
            h = trend_price + 0.0003
            l = trend_price - 0.0025   # deep dip → swing low
            c = trend_price - 0.0010
        else:
            o = trend_price
            h = trend_price + 0.0005
            l = trend_price - 0.0010
            c = trend_price - 0.0007
        candles.append(make_candle(i, o, h, l, c))
    return candles


def candles_with_break() -> list[Candle]:
    """
    Uptrend with swing lows at bars 0, 8, 16, 24, 32 (anchor2 = bar 32).
    Bars 33-38 continue up normally (no new swing lows).
    Bar 39 = break candle: flat wick, closes 60 pips BELOW the trendline —
             NOT a swing low so it cannot be hijacked as anchor2.
    Bars 40-45 = bearish follow-through.
    """
    candles = []
    base = 1.1000
    step = 0.0002

    for i in range(39):
        trend = base + i * step
        phase = i % 8
        if phase == 0:
            # Swing low
            candles.append(make_candle(i, trend + 0.0005, trend + 0.0018,
                                       trend - 0.0025, trend + 0.0012))
        elif phase == 4:
            # Swing high
            candles.append(make_candle(i, trend, trend + 0.0028,
                                       trend - 0.0004, trend + 0.0006))
        else:
            candles.append(make_candle(i, trend, trend + 0.0010,
                                       trend - 0.0004, trend + 0.0006))

    # Compute trendline at bar 39 from swings at bar 16 and bar 32
    p1_price = (base + 16 * step) - 0.0025   # swing low price at bar 16
    p2_price = (base + 32 * step) - 0.0025   # swing low price at bar 32
    tl_slope = (p2_price - p1_price) / (32 - 16)
    tl_at_39 = p1_price + tl_slope * (39 - 16)

    # Break candle — modest wick, close 60 pips below trendline
    brk_close = tl_at_39 - 0.0060
    trend_39  = base + 39 * step
    candles.append(make_candle(39,
        trend_39,
        trend_39 + 0.0003,    # tiny high — not a swing high
        brk_close - 0.0003,   # tiny low below close — NOT a deep swing low
        brk_close,
    ))

    # Follow-through bars
    for i in range(40, 46):
        mid = brk_close - (i - 39) * 0.0008
        candles.append(make_candle(i, mid, mid + 0.0003, mid - 0.0005, mid - 0.0004))

    return candles


# ------------------------------------------------------------------
# SwingDetector tests
# ------------------------------------------------------------------

class TestSwingDetector:

    def test_finds_swing_highs_in_downtrend(self):
        detector = SwingDetector(lookback=3)
        candles  = falling_candles(30)
        highs    = detector.get_swing_highs(candles)
        assert len(highs) > 0
        for h in highs:
            assert h.direction == TrendDirection.DOWN

    def test_finds_swing_lows_in_uptrend(self):
        detector = SwingDetector(lookback=3)
        candles  = rising_candles(30)
        lows     = detector.get_swing_lows(candles)
        assert len(lows) > 0
        for l in lows:
            assert l.direction == TrendDirection.UP

    def test_swing_prices_are_actual_candle_prices(self):
        detector = SwingDetector(lookback=2)
        candles  = rising_candles(20)
        lows     = detector.get_swing_lows(candles)
        for sw in lows:
            assert sw.price == candles[sw.index].low

    def test_min_bar_gap_respected(self):
        detector = SwingDetector(lookback=2, min_bar_gap=5)
        candles  = rising_candles(30)
        lows     = detector.get_swing_lows(candles)
        indices  = [s.index for s in lows]
        for i in range(1, len(indices)):
            assert indices[i] - indices[i-1] >= 5


# ------------------------------------------------------------------
# TrendlineFitter tests
# ------------------------------------------------------------------

class TestTrendlineFitter:

    def test_fits_uptrend_line(self):
        detector = SwingDetector(lookback=3)
        fitter   = TrendlineFitter(min_touches=2, min_angle_deg=0.001)
        candles  = rising_candles(40)
        _, lows  = detector.get_all_swings(candles)
        up_lines = fitter.fit_uptrend_lines(lows)
        assert len(up_lines) > 0
        for tl in up_lines:
            assert tl.direction == TrendDirection.UP
            assert tl.slope > 0

    def test_fits_downtrend_line(self):
        detector = SwingDetector(lookback=3)
        fitter   = TrendlineFitter(min_touches=2, min_angle_deg=0.001)
        candles  = falling_candles(40)
        highs, _ = detector.get_all_swings(candles)
        dn_lines = fitter.fit_downtrend_lines(highs)
        assert len(dn_lines) > 0
        for tl in dn_lines:
            assert tl.direction == TrendDirection.DOWN
            assert tl.slope < 0

    def test_price_at_uses_slope(self):
        detector = SwingDetector(lookback=3)
        fitter   = TrendlineFitter(min_touches=2, min_angle_deg=0.001)
        candles  = rising_candles(40)
        _, lows  = detector.get_all_swings(candles)
        up_lines = fitter.fit_uptrend_lines(lows)
        if up_lines:
            tl = up_lines[0]
            # price_at should equal intercept + slope * index
            expected = tl.slope * 10 + tl.intercept
            assert abs(tl.price_at(10) - expected) < 1e-9

    def test_insufficient_swings_returns_empty(self):
        fitter = TrendlineFitter()
        result = fitter.fit_uptrend_lines([])
        assert result == []


# ------------------------------------------------------------------
# BreakDetector tests
# ------------------------------------------------------------------

class TestBreakDetector:

    def test_detects_break_in_break_candles(self):
        candles    = candles_with_break()
        detector   = SwingDetector(lookback=3)
        fitter     = TrendlineFitter(min_touches=2, min_angle_deg=0.001)
        brk_detect = BreakDetector(buffer=0.0001, retest_window=5)

        _, lows  = detector.get_all_swings(candles)
        up_lines = fitter.fit_uptrend_lines(lows)

        breaks = brk_detect.scan(candles, up_lines)
        # At least one immediate break should be detected
        immediate = [b for b in breaks if b.break_type == BreakType.IMMEDIATE]
        assert len(immediate) > 0

    def test_break_direction_is_sell_for_uptrend_break(self):
        candles    = candles_with_break()
        detector   = SwingDetector(lookback=3)
        fitter     = TrendlineFitter(min_touches=2, min_angle_deg=1.0)
        brk_detect = BreakDetector(buffer=0.0001)

        _, lows  = detector.get_all_swings(candles)
        up_lines = fitter.fit_uptrend_lines(lows)
        breaks   = brk_detect.scan(candles, up_lines)

        for b in breaks:
            if b.break_type == BreakType.IMMEDIATE:
                assert b.signal_direction == SignalDirection.SELL


# ------------------------------------------------------------------
# TwelveDataAdapter tests
# ------------------------------------------------------------------

class TestTwelveDataAdapter:

    def test_parses_api_response(self):
        mock_data = {
            "values": [
                {"datetime": "2024-01-01 10:00:00", "open": "1.1010",
                 "high": "1.1020", "low": "1.1005", "close": "1.1015"},
                {"datetime": "2024-01-01 09:00:00", "open": "1.1000",
                 "high": "1.1015", "low": "1.0995", "close": "1.1010"},
            ]
        }
        candles = TwelveDataAdapter.from_api_response(mock_data)
        assert len(candles) == 2
        # Should be oldest first after reversal
        assert candles[0].timestamp < candles[1].timestamp
        assert candles[0].index == 0
        assert candles[1].index == 1

    def test_ema_calculation(self):
        candles = rising_candles(60, base=1.1000, step=0.0005)
        ema     = TwelveDataAdapter.ema(candles, period=50)
        assert ema is not None
        assert 1.09 < ema < 1.15

    def test_atr_calculation(self):
        candles = rising_candles(30)
        atr     = TwelveDataAdapter.atr(candles, period=14)
        assert atr is not None
        assert atr > 0


# ------------------------------------------------------------------
# Full service integration test
# ------------------------------------------------------------------

class TestTrendlineServiceIntegration:

    def test_full_pipeline_returns_signals(self):
        candles = candles_with_break()
        svc     = TrendlineService(
            swing_lookback=3,
            min_touches=2,
            min_angle_deg=1.0,
            break_buffer=0.0001,
            require_trend_align=False,  # disable H4 filter for test
            allowed_sessions=None,      # disable session filter for test
            min_rr=1.0,
        )
        signals = svc.process(
            symbol="EURUSD",
            timeframe="1h",
            candles=candles,
        )
        assert isinstance(signals, list)

    def test_granular_get_swings(self):
        candles  = rising_candles(30)
        svc      = TrendlineService()
        highs, lows = svc.get_swings(candles)
        assert isinstance(highs, list)
        assert isinstance(lows, list)

    def test_signal_to_dict_is_serialisable(self):
        import json
        candles = candles_with_break()
        svc     = TrendlineService(
            swing_lookback=3,
            min_touches=2,
            min_angle_deg=1.0,
            break_buffer=0.0001,
            require_trend_align=False,
            allowed_sessions=None,
            min_rr=1.0,
        )
        signals = svc.process("EURUSD", "1h", candles)
        for sig in signals:
            d = sig.to_dict()
            serialised = json.dumps(d)  # must not raise
            assert isinstance(serialised, str)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
