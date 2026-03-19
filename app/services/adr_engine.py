from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from app.core.config import LONDON_TIMEZONE
from app.services.market_data import get_time_series


def calculate_adr(symbol: str, period: int = 14):
    daily_data = get_time_series(symbol, "1day", period + 1)

    # Exclude today's forming candle (index 0)
    completed_days = daily_data[1: period + 1]

    ranges = []

    for candle in completed_days:
        high = float(candle["high"])
        low = float(candle["low"])
        ranges.append(high - low)

    adr = sum(ranges) / len(ranges)
    return adr


def calculate_today_range(symbol: str):
    h1_data = get_time_series(symbol, "1h", 24)

    london_tz = ZoneInfo(LONDON_TIMEZONE)
    now_london = datetime.now(london_tz)

    start_of_day = now_london.replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    highs = []
    lows = []

    for candle in h1_data:
        candle_time = datetime.strptime(
            candle["datetime"], "%Y-%m-%d %H:%M:%S"
        ).replace(tzinfo=london_tz)

        # ONLY include candles from today (London)
        if start_of_day <= candle_time <= now_london:
            highs.append(float(candle["high"]))
            lows.append(float(candle["low"]))

    if not highs:
        return 0

    return max(highs) - min(lows)


def calculate_adr_percent(symbol: str):
    adr = calculate_adr(symbol)
    today_range = calculate_today_range(symbol)
    
    if adr == 0:
        return 0

    return round((today_range / adr) * 100, 2)