"""
trendline_service/models.py
---------------------------
Dataclasses for all trendline service types.
Fully typed, serialisable to dict for FastAPI response models.
"""

from __future__ import annotations
from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from typing import Optional


class TrendDirection(str, Enum):
    UP   = "up"    # drawn from swing lows  → bullish structure
    DOWN = "down"  # drawn from swing highs → bearish structure


class BreakType(str, Enum):
    IMMEDIATE = "immediate"  # entry on break candle close
    RETEST    = "retest"     # entry after price returns to trendline


class SignalDirection(str, Enum):
    BUY  = "BUY"
    SELL = "SELL"


# ---------------------------------------------------------------------------

@dataclass
class Candle:
    """Single OHLCV candle. index = position in list (0 = oldest)."""
    index:     int
    timestamp: datetime
    open:      float
    high:      float
    low:       float
    close:     float
    volume:    float = 0.0


@dataclass
class SwingPoint:
    """A confirmed swing high or swing low."""
    index:       int           # position in candle list
    timestamp:   datetime
    price:       float         # high price for swing high, low price for swing low
    direction:   TrendDirection  # UP = swing low, DOWN = swing high

    def to_dict(self) -> dict:
        d = asdict(self)
        d["timestamp"] = self.timestamp.isoformat()
        d["direction"] = self.direction.value
        return d


@dataclass
class Trendline:
    """
    A fitted trendline defined by two anchor swing points.
    slope / intercept are in price-per-candle-index units.
    """
    id:           str            # unique key e.g. "up_12_27"
    direction:    TrendDirection
    slope:        float
    intercept:    float
    anchor1:      SwingPoint
    anchor2:      SwingPoint     # more recent anchor
    touches:      int = 2        # confirmed touches (>=2 to be valid)
    is_broken:    bool = False
    broken_at:    Optional[datetime] = None
    broken_index: Optional[int] = None

    def price_at(self, index: int) -> float:
        """Return trendline price at any candle index."""
        return self.slope * index + self.intercept

    def to_dict(self) -> dict:
        return {
            "id":           self.id,
            "direction":    self.direction.value,
            "slope":        self.slope,
            "intercept":    self.intercept,
            "anchor1":      self.anchor1.to_dict(),
            "anchor2":      self.anchor2.to_dict(),
            "touches":      self.touches,
            "is_broken":    self.is_broken,
            "broken_at":    self.broken_at.isoformat() if self.broken_at else None,
            "broken_index": self.broken_index,
        }


@dataclass
class TrendlineBreak:
    """A confirmed break of a trendline."""
    trendline:       Trendline
    signal_direction: SignalDirection  # BUY (broke downtrend) or SELL (broke uptrend)
    break_candle:    Candle
    tl_price_at_break: float
    break_type:      BreakType = BreakType.IMMEDIATE

    # Populated for RETEST breaks
    retest_candle:   Optional[Candle] = None

    def to_dict(self) -> dict:
        return {
            "trendline":          self.trendline.to_dict(),
            "signal_direction":   self.signal_direction.value,
            "break_type":         self.break_type.value,
            "break_candle_time":  self.break_candle.timestamp.isoformat(),
            "break_candle_close": self.break_candle.close,
            "tl_price_at_break":  self.tl_price_at_break,
            "retest_candle_time": self.retest_candle.timestamp.isoformat()
                                  if self.retest_candle else None,
        }


@dataclass
class TrendlineSignal:
    """
    Final enriched signal ready for VisionTrader's signal engine.
    Combines break detection with SL/TP, session, and trend filter results.
    """
    symbol:           str
    timeframe:        str
    direction:        SignalDirection
    entry_price:      float
    stop_loss:        float
    take_profit:      float
    risk_reward:      float
    break_info:       TrendlineBreak
    session:          str            # "london" | "new_york" | "asia" | "off"
    h4_ema50:         Optional[float] = None
    trend_aligned:    bool = True
    confidence:       float = 0.0    # 0.0 – 1.0
    reasons:          list[str] = field(default_factory=list)
    timestamp:        datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict:
        return {
            "symbol":        self.symbol,
            "timeframe":     self.timeframe,
            "direction":     self.direction.value,
            "entry_price":   self.entry_price,
            "stop_loss":     self.stop_loss,
            "take_profit":   self.take_profit,
            "risk_reward":   self.risk_reward,
            "session":       self.session,
            "h4_ema50":      self.h4_ema50,
            "trend_aligned": self.trend_aligned,
            "confidence":    round(self.confidence, 2),
            "reasons":       self.reasons,
            "timestamp":     self.timestamp.isoformat(),
            "break_info":    self.break_info.to_dict(),
        }
