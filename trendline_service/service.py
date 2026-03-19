"""
trendline_service/service.py
-----------------------------
TrendlineService — the single facade class you import into VisionTrader.

Composes SwingDetector → TrendlineFitter → BreakDetector → SignalBuilder
into one clean interface.

Typical usage:

    from trendline_service import TrendlineService

    svc = TrendlineService()

    # From raw TwelveData JSON:
    signals = svc.process_from_api(
        symbol="EURUSD",
        timeframe="1h",
        api_data=response_json,        # TwelveData /time_series response
        h4_api_data=h4_response_json,  # H4 data for EMA50 filter
    )

    for sig in signals:
        print(sig.to_dict())
"""

from __future__ import annotations
from typing import Any, Optional, Sequence

from .models       import Candle, Trendline, TrendlineBreak, TrendlineSignal
from .swing_detector   import SwingDetector
from .trendline_fitter import TrendlineFitter
from .break_detector   import BreakDetector
from .signal_builder   import SignalBuilder
from .adapters         import TwelveDataAdapter


class TrendlineService:
    """
    Full trendline analysis pipeline.
    All sub-components are individually configurable via constructor args.
    """

    def __init__(
        self,
        # Swing detection
        swing_lookback:    int   = 3,
        swing_min_pip_gap: float = 0.0,

        # Trendline fitting
        min_touches:       int   = 2,
        touch_tolerance:   float = 0.0003,
        min_angle_deg:     float = 5.0,
        max_lines:         int   = 3,

        # Break detection
        break_buffer:      float = 0.0002,
        retest_tolerance:  float = 0.0005,
        retest_window:     int   = 10,

        # Signal building
        atr_sl_multiplier: float      = 1.5,
        atr_tp_multiplier: float      = 3.0,
        allowed_sessions:  list[str]  = None,
        require_trend_align: bool     = True,
        min_rr:            float      = 1.5,
    ):
        self.detector = SwingDetector(
            lookback=swing_lookback,
            min_pip_gap=swing_min_pip_gap,
        )
        self.fitter = TrendlineFitter(
            min_touches=min_touches,
            touch_tolerance=touch_tolerance,
            min_angle_deg=min_angle_deg,
            max_lines=max_lines,
        )
        self.break_detector = BreakDetector(
            buffer=break_buffer,
            retest_tolerance=retest_tolerance,
            retest_window=retest_window,
        )
        self.signal_builder = SignalBuilder(
            atr_sl_multiplier=atr_sl_multiplier,
            atr_tp_multiplier=atr_tp_multiplier,
            allowed_sessions=allowed_sessions,
            require_trend_align=require_trend_align,
            min_rr=min_rr,
        )

    # ------------------------------------------------------------------
    # Primary entry points
    # ------------------------------------------------------------------

    def process_from_api(
        self,
        symbol:       str,
        timeframe:    str,
        api_data:     dict[str, Any],
        h4_api_data:  Optional[dict[str, Any]] = None,
        live_only:    bool = False,
    ) -> list[TrendlineSignal]:
        """
        Full pipeline from raw TwelveData API responses.

        Args:
            symbol       : e.g. "EURUSD"
            timeframe    : e.g. "1h", "15min"
            api_data     : TwelveData /time_series JSON for the trading TF
            h4_api_data  : TwelveData /time_series JSON for H4 (EMA50 filter)
            live_only    : if True, only return signals on the most recent candle

        Returns:
            List of TrendlineSignal objects ready to persist / alert
        """
        candles    = TwelveDataAdapter.from_api_response(api_data)
        h4_candles = TwelveDataAdapter.from_api_response(h4_api_data) if h4_api_data else []

        h4_ema50 = TwelveDataAdapter.ema(h4_candles, period=50) if h4_candles else None
        atr      = TwelveDataAdapter.atr(candles, period=14)

        return self.process(
            symbol=symbol,
            timeframe=timeframe,
            candles=candles,
            h4_ema50=h4_ema50,
            atr=atr,
            live_only=live_only,
        )

    def process(
        self,
        symbol:    str,
        timeframe: str,
        candles:   list[Candle],
        h4_ema50:  Optional[float] = None,
        atr:       Optional[float] = None,
        live_only: bool = False,
    ) -> list[TrendlineSignal]:
        """
        Full pipeline from pre-built Candle objects.
        Use this if you're managing candle data yourself.
        """
        if len(candles) < 10:
            return []

        # 1 — Swing detection
        swing_highs, swing_lows = self.detector.get_all_swings(candles)

        # 2 — Trendline fitting
        up_lines, down_lines = self.fitter.fit_all(swing_highs, swing_lows)
        all_lines = up_lines + down_lines

        if not all_lines:
            return []

        # 3 — Break detection
        if live_only:
            breaks = self.break_detector.scan_latest(candles, all_lines)
        else:
            breaks = self.break_detector.scan(candles, all_lines)

        if not breaks:
            return []

        # 4 — Signal building
        signals = self.signal_builder.build_many(
            symbol=symbol,
            timeframe=timeframe,
            breaks=breaks,
            candles=candles,
            h4_ema50=h4_ema50,
            atr=atr,
        )

        return signals

    # ------------------------------------------------------------------
    # Granular methods (for custom pipelines)
    # ------------------------------------------------------------------

    def get_swings(
        self, candles: list[Candle]
    ) -> tuple[list, list]:
        """Return (swing_highs, swing_lows) — useful for charting."""
        return self.detector.get_all_swings(candles)

    def get_trendlines(
        self,
        swing_highs: list,
        swing_lows:  list,
    ) -> tuple[list[Trendline], list[Trendline]]:
        """Return (uptrend_lines, downtrend_lines) — useful for charting."""
        return self.fitter.fit_all(swing_highs, swing_lows)

    def get_breaks(
        self,
        candles:    list[Candle],
        trendlines: list[Trendline],
        live_only:  bool = False,
    ) -> list[TrendlineBreak]:
        """Return raw break events without signal enrichment."""
        if live_only:
            return self.break_detector.scan_latest(candles, trendlines)
        return self.break_detector.scan(candles, trendlines)
