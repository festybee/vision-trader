from app.services.market_data import get_time_series
from app.services.asian_range_engine import get_asian_range


def detect_london_breakout(symbol: str):
    """
    Detects if price has broken OUT of the Asian range during London session.

    A breakout requires a candle CLOSE beyond the level — not just a wick.
    A wick through the level without a close is a SWEEP (liquidity grab),
    which is handled by detect_liquidity_sweep and implies the opposite direction.

    Bullish Breakout  : candle closes ABOVE asian_high → continuation BUY
    Bearish Breakout  : candle closes BELOW asian_low  → continuation SELL
    """
    asian_range = get_asian_range(symbol)

    if asian_range is None:
        return {"breakout": "No Data", "broken_level": None, "candles_ago": None, "stale": False}

    asian_high = float(asian_range["asian_high"])
    asian_low  = float(asian_range["asian_low"])

    data = get_time_series(symbol, "1h", 8)

    breakout     = "No Breakout"
    broken_level = None
    candles_ago  = None

    for i, candle in enumerate(data):
        close = float(candle["close"])  # close confirms breakout — wick alone does not

        if close > asian_high:
            breakout     = "Bullish Breakout"
            broken_level = round(asian_high, 5)
            candles_ago  = i
            break

        elif close < asian_low:
            breakout     = "Bearish Breakout"
            broken_level = round(asian_low, 5)
            candles_ago  = i
            break

    stale = candles_ago is not None and candles_ago > 4

    return {
        "breakout":      breakout,
        "broken_level":  broken_level,
        "candles_ago":   candles_ago,
        "stale":         stale
    }