from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import logging

logger = logging.getLogger(__name__)

from app.services.market_data import get_time_series


def get_asian_range(symbol: str):
    """
    Calculates Asian session high and low.
    Session: 00:00 -> 06:00 London time.

    Only uses candles from the current or previous calendar day to prevent
    stale cache data (e.g. from months ago) poisoning the Asian range.
    """

    london = ZoneInfo("Europe/London")
    now_london = datetime.now(timezone.utc).astimezone(london)

    # Accept candles from today or yesterday only — anything older is stale
    today     = now_london.date()
    yesterday = today - timedelta(days=1)

    # get last 30 H1 candles (covers 30h — ensures we always have a full session)
    candles = get_time_series(symbol, "1h", 30)

    asian_high = None
    asian_low  = None

    for candle in candles:
        # TwelveData returns datetime already in London time (timezone=Europe/London)
        # Use fromisoformat then replace to tag it — it is already the correct time
        candle_time_london = datetime.fromisoformat(candle["datetime"]).replace(tzinfo=london)
        candle_date = candle_time_london.date()
        hour        = candle_time_london.hour

        # Only accept candles from today or yesterday
        if candle_date not in (today, yesterday):
            continue

        # Asian session window: 00:00–06:00 London
        if 0 <= hour < 6:
            high = float(candle["high"])
            low  = float(candle["low"])

            if asian_high is None or high > asian_high:
                asian_high = high
            if asian_low is None or low < asian_low:
                asian_low = low

    if asian_high is None or asian_low is None:
        return None

    # Sanity check — Asian range should be tight (< 300 pips for majors)
    # If it exceeds this, the data is likely stale or corrupted
    pip_size   = 0.01 if "JPY" in symbol else 0.0001
    range_pips = abs(asian_high - asian_low) / pip_size
    if range_pips > 500:
        logger.warning(
            f"{symbol} Asian range sanity check failed — "
            f"high={asian_high} low={asian_low} range={range_pips:.0f} pips. "
            f"Data likely stale. Returning None."
        )
        return None

    return {
        "asian_high":  asian_high,
        "asian_low":   asian_low,
        "asian_range": abs(asian_high - asian_low)
    }