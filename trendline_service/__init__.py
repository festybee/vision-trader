"""
trendline_service
-----------------
Standalone swing detection + trendline fitting service for VisionTrader.

Public API:

    from trendline_service import TrendlineService
    from trendline_service import (
        Candle, SwingPoint, Trendline, TrendlineBreak, TrendlineSignal,
        TrendDirection, SignalDirection, BreakType,
    )
    from trendline_service import TwelveDataAdapter
"""

from .service          import TrendlineService
from .models           import (
    Candle,
    SwingPoint,
    Trendline,
    TrendlineBreak,
    TrendlineSignal,
    TrendDirection,
    SignalDirection,
    BreakType,
)
from .adapters         import TwelveDataAdapter
from .swing_detector   import SwingDetector
from .trendline_fitter import TrendlineFitter
from .break_detector   import BreakDetector
from .signal_builder   import SignalBuilder

__all__ = [
    "TrendlineService",
    "TwelveDataAdapter",
    "SwingDetector",
    "TrendlineFitter",
    "BreakDetector",
    "SignalBuilder",
    "Candle",
    "SwingPoint",
    "Trendline",
    "TrendlineBreak",
    "TrendlineSignal",
    "TrendDirection",
    "SignalDirection",
    "BreakType",
]
