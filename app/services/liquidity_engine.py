from app.services.market_data import get_time_series
from app.services.asian_range_engine import get_asian_range
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo


def get_previous_day_levels(symbol: str):
    """
    Returns previous day's high and low
    """
    daily_data = get_time_series(symbol, "1day", 2)
    previous_day = daily_data[1]

    return {
        "previous_high": float(previous_day["high"]),
        "previous_low":  float(previous_day["low"])
    }


def detect_liquidity_sweep(symbol: str):
    """
    ICT-correct sweep detection with close-back confirmation.

    A sweep requires TWO things:
      1. A wick through the Asian High/Low (price pierces the level intrabar)
      2. The SAME or NEXT candle closes BACK inside the Asian range
         → This close-back is institutional confirmation of the reversal.

    Without the close-back:
      - If price wicks AND closes beyond the level → breakout, not sweep
        (handled by london_breakout_engine as continuation)
      - If price wicks but hasn't closed back yet → unconfirmed, return Neutral

    Outcomes returned:
      confirmed=True  → valid ICT sweep, bias assigned (BUY or SELL)
      confirmed=False, sweep detected → unconfirmed, waiting for close-back
      No Sweep        → no level pierced in lookback window
    """
    asian_range = get_asian_range(symbol)

    if asian_range is None:
        return {"event": "No Data", "swept_level": None, "candles_ago": None,
                "stale": False, "confirmed": False}

    asian_high = asian_range["asian_high"]
    asian_low  = asian_range["asian_low"]

    # Look back 10 H1 candles — enough window without going stale
    data = get_time_series(symbol, "1h", 10)

    if not data:
        return {"event": "No Data", "swept_level": None, "candles_ago": None,
                "stale": False, "confirmed": False}

    sweep_event  = "No Sweep"
    swept_level  = None
    candles_ago  = None
    confirmed    = False

    for i, candle in enumerate(data):
        high  = float(candle["high"])
        low   = float(candle["low"])
        close = float(candle["close"])

        # ── Asian High Swept ─────────────────────────────────────────
        if high > asian_high:
            sweep_event = "Asian High Swept"
            swept_level = asian_high
            candles_ago = i

            # Confirmation: close-back BELOW asian_high (same or next candle)
            # Same candle close-back: wick above but closes back inside range
            if close < asian_high:
                confirmed = True
            # Next candle close-back: check previous candle (index i-1, which is newer)
            elif i > 0:
                prev_close = float(data[i - 1]["close"])
                if prev_close < asian_high:
                    confirmed = True
            break

        # ── Asian Low Swept ──────────────────────────────────────────
        if low < asian_low:
            sweep_event = "Asian Low Swept"
            swept_level = asian_low
            candles_ago = i

            # Confirmation: close-back ABOVE asian_low (same or next candle)
            if close > asian_low:
                confirmed = True
            elif i > 0:
                prev_close = float(data[i - 1]["close"])
                if prev_close > asian_low:
                    confirmed = True
            break

    # Stale: sweep happened more than 2 candles ago — setup has played out.
    # Week 1 analysis showed sweeps from 3-4 candles ago still firing in
    # NY Continuation 12+ hours later. Tightening to 2 candles means only
    # very fresh sweeps (within 2 hours of detection) produce signals.
    stale = candles_ago is not None and candles_ago > 2

    return {
        "event":       sweep_event,
        "swept_level": round(swept_level, 5) if swept_level else None,
        "candles_ago": candles_ago,
        "stale":       stale,
        "confirmed":   confirmed,
    }