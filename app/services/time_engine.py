from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from app.core.config import LONDON_TIMEZONE


def get_london_time():
    now_utc = datetime.now(timezone.utc)
    london_tz = ZoneInfo(LONDON_TIMEZONE)
    return now_utc.astimezone(london_tz)


def get_market_state():
    now = get_london_time()
    hour = now.hour

    if 0 <= hour < 6:
        return "Asian Session"
    elif 6 <= hour < 8:
        return "Pre-London"
    elif 8 <= hour < 11:
        return "London Expansion"
    elif 11 <= hour < 13:
        return "London Development"
    elif 13 <= hour < 16:
        return "NY Expansion"
    elif 16 <= hour < 17:
        return "London Close"
    elif 17 <= hour < 20:
        return "NY Continuation"
    elif 20 <= hour < 22:
        return "NY Wind Down"
    else:
        return "Sydney Open"
    

def get_expansion_candle(latest_time):

    # latest_time example: "2026-03-04 20:00:00"
    time_obj = datetime.strptime(latest_time, "%Y-%m-%d %H:%M:%S")

    hour = time_obj.hour

    london_start = 8
    ny_end = 22

    if hour < london_start or hour >= ny_end:
        return 0

    expansion_candle = hour - london_start + 1

    return expansion_candle