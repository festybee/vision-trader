from app.services.market_data import get_time_series


def calculate_atr(symbol: str, period: int = 14) -> float:
    """
    Calculate Average True Range over `period` H1 candles.
    True Range = max(high-low, abs(high-prev_close), abs(low-prev_close))
    Returns ATR in price units (not pips).
    """
    data = get_time_series(symbol, "1h", period + 1)
    if len(data) < 2:
        return 0.0

    true_ranges = []
    for i in range(len(data) - 1):
        high       = float(data[i]["high"])
        low        = float(data[i]["low"])
        prev_close = float(data[i + 1]["close"])
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        true_ranges.append(tr)

    return sum(true_ranges[:period]) / min(len(true_ranges), period)


def detect_volatility(symbol: str) -> dict:
    """
    Returns volatility state and ATR value.
    State: Contracting / Normal / Expanding / Extreme
    ATR:   14-period ATR in price units
    """
    data = get_time_series(symbol, "1h", 6)
    if not data:
        return {"state": "Normal", "atr": 0.0}

    ranges = [float(c["high"]) - float(c["low"]) for c in data]
    avg_range   = sum(ranges) / len(ranges)
    latest_range = ranges[0]

    if latest_range < avg_range * 0.7:
        state = "Contracting"
    elif latest_range > avg_range * 1.5:
        state = "Extreme"
    elif latest_range > avg_range * 1.3:
        state = "Expanding"
    else:
        state = "Normal"

    atr = calculate_atr(symbol)
    return {"state": state, "atr": atr}