from datetime import datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo

SESSIONS_UTC = {
    "Sydney":   {"open": time(22, 0), "close": time(7, 0)},
    "Tokyo":    {"open": time(0, 0),  "close": time(9, 0)},
    "London":   {"open": time(8, 0),  "close": time(17, 0)},
    "New York": {"open": time(13, 0), "close": time(22, 0)},
}


MARKET_OPEN_DAY  = 6   # Sunday (weekday() returns 6)
MARKET_OPEN_UTC  = time(22, 0)   # Sydney opens
MARKET_CLOSE_DAY = 4   # Friday (weekday() returns 4)
MARKET_CLOSE_UTC = time(22, 0)   # Sydney closes


def is_market_open(now_utc: datetime = None) -> bool:
    """Returns False during the Saturday + Sunday pre-open window."""
    if now_utc is None:
        now_utc = get_current_utc()

    weekday = now_utc.weekday()  # 0=Mon, 4=Fri, 5=Sat, 6=Sun

    # Saturday — always closed
    if weekday == 5:
        return False

    # Friday after 22:00 UTC — closed
    if weekday == 4 and now_utc.time() >= MARKET_CLOSE_UTC:
        return False

    # Sunday before 22:00 UTC — closed
    if weekday == 6 and now_utc.time() < MARKET_OPEN_UTC:
        return False

    return True


def next_market_open(now_utc: datetime = None) -> datetime:
    """Returns the datetime of the next Sunday 22:00 UTC market open."""
    if now_utc is None:
        now_utc = get_current_utc()

    weekday = now_utc.weekday()

    # Days until next Sunday
    days_until_sunday = (6 - weekday) % 7

    # If it's already Sunday but before 22:00, open is today
    if weekday == 6 and now_utc.time() < MARKET_OPEN_UTC:
        days_until_sunday = 0
    # If it's Sunday after 22:00, next open is next Sunday (shouldn't happen
    # since market would be open, but safety net)
    elif weekday == 6 and now_utc.time() >= MARKET_OPEN_UTC:
        days_until_sunday = 7

    open_date = now_utc.date() + timedelta(days=days_until_sunday)
    return datetime.combine(open_date, MARKET_OPEN_UTC, tzinfo=ZoneInfo("UTC"))


def convert_sessions(user_timezone: str):
    tz = ZoneInfo(user_timezone)
    now_utc = datetime.now(ZoneInfo("UTC"))          # ← full datetime, not .time()
    results = {}

    for name, session in SESSIONS_UTC.items():       # ← dict access after bug #2 fix
        open_dt  = datetime.combine(now_utc.date(), session["open"]).replace(tzinfo=ZoneInfo("UTC"))
        close_dt = datetime.combine(now_utc.date(), session["close"]).replace(tzinfo=ZoneInfo("UTC"))

        open_local  = open_dt.astimezone(tz)
        close_local = close_dt.astimezone(tz)

        results[name] = {
            "open":  open_local.strftime("%H:%M"),
            "close": close_local.strftime("%H:%M"),
        }

    return results


def get_full_session_table(user_timezone: str):
    now_utc = datetime.now(ZoneInfo("UTC"))
    user_tz = ZoneInfo(user_timezone)

    # ── Weekend check ──────────────────────────────────
    if not is_market_open(now_utc):
        market_open_dt = next_market_open(now_utc)
        seconds_to_open = int((market_open_dt - now_utc).total_seconds())

        sessions_output = [{
            "name": name,
            "open_local": "—",
            "close_local": "—",
            "is_active": False,
            "next_event": "market opens",
            "seconds_remaining": seconds_to_open,
            "market_closed": True
        } for name in SESSIONS_UTC]

        return {
            "local_time": now_utc.astimezone(user_tz).strftime("%Y-%m-%d %H:%M:%S"),
            "market_closed": True,
            "market_opens": market_open_dt.astimezone(user_tz).strftime("%Y-%m-%d %H:%M:%S"),
            "sessions": sessions_output
        }
    # ──────────────────────────────────────────────────

    sessions_output = []

    for name, session in SESSIONS_UTC.items():
        open_dt  = datetime.combine(now_utc.date(), session["open"],  tzinfo=ZoneInfo("UTC"))
        close_dt = datetime.combine(now_utc.date(), session["close"], tzinfo=ZoneInfo("UTC"))

        if close_dt <= open_dt:
            close_dt += timedelta(days=1)

        if now_utc > close_dt:
            open_dt  += timedelta(days=1)
            close_dt += timedelta(days=1)

        is_active = open_dt <= now_utc <= close_dt

        seconds_remaining = int(
            (close_dt if is_active else open_dt - now_utc).total_seconds()
        ) if not is_active else int((close_dt - now_utc).total_seconds())

        sessions_output.append({
            "name": name,
            "open_local":        open_dt.astimezone(user_tz).strftime("%Y-%m-%d %H:%M:%S"),
            "close_local":       close_dt.astimezone(user_tz).strftime("%Y-%m-%d %H:%M:%S"),
            "is_active":         is_active,
            "next_event":        "closes" if is_active else "opens",
            "seconds_remaining": seconds_remaining,
            "market_closed":     False
        })

    return {
        "local_time": now_utc.astimezone(user_tz).strftime("%Y-%m-%d %H:%M:%S"),
        "market_closed": False,
        "sessions": sessions_output
    }


def get_current_utc():
    return datetime.now(timezone.utc) 


def is_session_active(session_name: str, now: datetime = None):
    if now is None:
        now = get_current_utc()

    # Weekend — nothing is active
    if not is_market_open(now):
        return False

    session = SESSIONS_UTC[session_name]
    open_time  = session["open"]
    close_time = session["close"]
    current_time = now.time()

    if open_time > close_time:
        return current_time >= open_time or current_time < close_time
    else:
        return open_time <= current_time < close_time


def get_active_sessions():
    now = get_current_utc()

    # Weekend — market closed
    if not is_market_open(now):
        return []

    return [name for name in SESSIONS_UTC if is_session_active(name, now)]


def get_time_until_next_session(session_name: str):
    now = get_current_utc()
    session = SESSIONS_UTC[session_name]

    today_open = datetime.combine(now.date(), session["open"])

    if today_open < now:
        today_open += timedelta(days=1)

    return (today_open - now)


def get_overlap(session_a: str, session_b: str):
    a = SESSIONS_UTC[session_a]
    b = SESSIONS_UTC[session_b]

    latest_open = max(a["open"], b["open"])
    earliest_close = min(a["close"], b["close"])

    if latest_open < earliest_close:
        return (latest_open, earliest_close)

    return None


def get_market_state(now_local):
    hour = now_local.hour

    # London Expansion
    if 8 <= hour < 11:
        return {
            "state": "London Expansion",
            "intensity": "High",
            "session": "London"
        }

    # NY Expansion
    if 13 <= hour < 16:
        return {
            "state": "New York Expansion",
            "intensity": "High",
            "session": "New York"
        }

    # London Mid
    if 11 <= hour < 13:
        return {
            "state": "London Development",
            "intensity": "Moderate",
            "session": "London"
        }

    return {
        "state": "Low Momentum",
        "intensity": "Low",
        "session": None
    }