def calculate_trade_bias(expansion_candle: int, adr_percent: float, session: str):

    if adr_percent > 100:
        return "Mean Reversion Risk"

    if expansion_candle <= 2 and adr_percent < 35:
        return "High Probability Breakout"

    if 2 <= expansion_candle <= 4 and 35 <= adr_percent < 70:
        return "Trend Continuation"

    if expansion_candle >= 4 and 70 <= adr_percent <= 100:
        return "Late Trend"

    return "Neutral"