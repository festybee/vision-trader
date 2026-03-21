"""
trend_filter.py
───────────────────────────────────────────────────────────────
H4 trend filter using EMA50 on the 4-hour chart.

Purpose:
  Prevents counter-trend trades — only allow a bias if the H4
  trend agrees with the sweep direction.

  Buy Bias  → H4 must be bullish (price above EMA50)
  Sell Bias → H4 must be bearish (price below EMA50)

  If H4 disagrees → suppress the bias regardless of sweep.
  This alone eliminates the majority of false signals.

EMA50 chosen because:
  - Standard institutional trend filter
  - Smooth enough to ignore noise, reactive enough to catch turns
  - Works across all forex pairs without parameter tuning
"""

import logging
from app.services.market_data import get_time_series

logger = logging.getLogger(__name__)

MIN_CANDLES = 50  # need at least 50 candles to compute EMA50


def _ema(values: list[float], period: int) -> list[float]:
    """Exponential moving average — standard Wilder/EMA formula."""
    if len(values) < period:
        return []
    k = 2 / (period + 1)
    ema = [sum(values[:period]) / period]  # seed with SMA
    for price in values[period:]:
        ema.append(price * k + ema[-1] * (1 - k))
    return ema


def get_h4_trend(symbol: str) -> dict:
    """
    Returns H4 trend direction and EMA50 value.

    Returns:
      {
        "trend":    "Bullish" | "Bearish" | "Neutral" | "No Data",
        "ema50":    float | None,
        "price":    float | None,
        "agrees":   callable — pass bias string, returns True/False
      }
    """
    try:
        # Fetch 60 H4 candles — enough for EMA50 + warm-up
        data = get_time_series(symbol, "4h", 60)
        if not data or len(data) < MIN_CANDLES:
            return {"trend": "No Data", "ema50": None, "price": None}

        # data[0] = most recent, reverse to chronological for EMA calc
        closes = [float(c["close"]) for c in reversed(data)]
        ema_values = _ema(closes, 50)

        if not ema_values:
            return {"trend": "No Data", "ema50": None, "price": None}

        current_price = closes[-1]
        current_ema   = ema_values[-1]

        # Trend = relationship of current price to EMA50
        # Add a small buffer (0.5× ATR equivalent) to avoid calling
        # Neutral when price is hugging the EMA
        pip = 0.01 if "JPY" in symbol else 0.0001
        buffer = 10 * pip  # 10 pip buffer — price must be clearly above/below EMA
        # Increased from 5 to 10 pips: a 5-pip buffer was too sensitive,
        # calling Bullish/Bearish when price was just nicking the EMA.
        # 10 pips means the trend must be established before signalling.

        if current_price > current_ema + buffer:
            trend = "Bullish"
        elif current_price < current_ema - buffer:
            trend = "Bearish"
        else:
            trend = "Neutral"  # price hugging EMA — no clear trend

        return {
            "trend": trend,
            "ema50": round(current_ema, 5 if "JPY" not in symbol else 3),
            "price": round(current_price, 5 if "JPY" not in symbol else 3),
        }

    except Exception as e:
        logger.warning(f"H4 trend filter failed for {symbol}: {e}")
        return {"trend": "No Data", "ema50": None, "price": None}


def h4_agrees_with_bias(h4_trend: str, bias: str) -> bool:
    """
    Returns True if H4 trend agrees with the proposed trade bias.
    Neutral H4 = no confirmation = block the trade.

    Buy  bias requires Bullish H4
    Sell bias requires Bearish H4
    Continuation follows breakout direction — same rules apply
    """
    if h4_trend == "No Data":
        return True   # don't block if data unavailable — fail open

    if h4_trend == "Neutral":
        return False  # price hugging EMA — no trend confirmation, block trade
        # Week 1 analysis: sells fired during a Neutral→Bullish H4 transition,
        # all lost. Neutral is a genuine "no edge" state — blocking is correct.

    is_buy  = any(b in bias for b in ("Buy Bias", "Buy Continuation"))
    is_sell = any(b in bias for b in ("Sell Bias", "Sell Continuation"))

    if is_buy  and h4_trend == "Bullish":
        return True
    if is_sell and h4_trend == "Bearish":
        return True

    return False  # trend disagrees — block