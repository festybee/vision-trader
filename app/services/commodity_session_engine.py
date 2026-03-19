"""
commodity_session_engine.py
────────────────────────────────────────────────────────────────
Session state for commodity markets — M5 trading oriented.

CME commodities (Corn, Wheat) have two distinct windows:
  - Overnight / electronic session  (01:00–07:45 London)
  - Regular / pit session           (09:30–19:45 London)

ICE commodities (Coffee) have a single window:
  - Regular session                 (10:15–18:30 London)

The first 15 minutes after a regular session open are flagged
as "High Volatility Open" — spreads are wide, fills are poor,
and the overnight range often gets swept in this window.
The 15 minutes before close are flagged "Pre-Close".
"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from app.core.config import COMMODITY_SESSIONS, LONDON_TIMEZONE


def _london_now() -> datetime:
    return datetime.now(ZoneInfo(LONDON_TIMEZONE))


def _in_window(now_t: time, open_t: time, close_t: time) -> bool:
    return open_t <= now_t < close_t


def is_commodity_market_open(symbol: str, now: datetime = None) -> bool:
    """
    True if the exchange for this symbol is currently trading
    (either overnight or regular session, weekday only).
    """
    if symbol not in COMMODITY_SESSIONS:
        return False
    if now is None:
        now = _london_now()
    if now.weekday() >= 5:
        return False

    cfg   = COMMODITY_SESSIONS[symbol]
    now_t = now.time()

    if cfg["type"] == "single":
        o = cfg["regular"]["open"]
        c = cfg["regular"]["close"]
        return _in_window(now_t, time(*o), time(*c))
    else:
        # split: overnight OR regular
        oo = cfg["overnight"]["open"]
        oc = cfg["overnight"]["close"]
        ro = cfg["regular"]["open"]
        rc = cfg["regular"]["close"]
        return (
            _in_window(now_t, time(*oo), time(*oc)) or
            _in_window(now_t, time(*ro), time(*rc))
        )


def get_commodity_session_state(symbol: str, now: datetime = None) -> dict:
    """
    Returns a full session descriptor for M5 traders:

      state         — detailed phase (e.g. "High Volatility Open", "Mid Session")
      is_open       — bool: is the exchange currently trading
      session_type  — "overnight" | "regular" | "closed"
      exchange      — "ICE" | "CME"
      unit          — price unit label for display
      tick_size     — minimum price increment
      tick_value    — USD value of one tick per contract
      open_time     — regular session open "HH:MM" (London)
      close_time    — regular session close "HH:MM" (London)
      minutes_open  — minutes elapsed since session open (None if closed)
      minutes_to_close — minutes until session closes (None if closed)
      overnight_range_context — True if CME and we are in/just after overnight
    """
    default = {
        "state":                  "Unknown Symbol",
        "is_open":                False,
        "session_type":           "closed",
        "exchange":               "—",
        "unit":                   "—",
        "tick_size":              None,
        "tick_value":             None,
        "open_time":              "—",
        "close_time":             "—",
        "minutes_open":           None,
        "minutes_to_close":       None,
        "overnight_range_context": False
    }
    if symbol not in COMMODITY_SESSIONS:
        return default

    if now is None:
        now = _london_now()

    cfg     = COMMODITY_SESSIONS[symbol]
    now_t   = now.time()
    weekday = now.weekday()

    # ── Base metadata ─────────────────────────────────────
    result = {
        "state":                  "—",
        "is_open":                False,
        "session_type":           "closed",
        "exchange":               cfg["exchange"],
        "unit":                   cfg["unit"],
        "tick_size":              cfg["tick_size"],
        "tick_value":             cfg["tick_value"],
        "open_time":              f"{cfg['regular']['open'][0]:02d}:{cfg['regular']['open'][1]:02d}",
        "close_time":             f"{cfg['regular']['close'][0]:02d}:{cfg['regular']['close'][1]:02d}",
        "minutes_open":           None,
        "minutes_to_close":       None,
        "overnight_range_context": False
    }

    # ── Weekend ───────────────────────────────────────────
    if weekday >= 5:
        result["state"] = "Weekend — Closed"
        return result

    reg_open  = time(*cfg["regular"]["open"])
    reg_close = time(*cfg["regular"]["close"])

    # ── Single-session (ICE Coffee) ───────────────────────
    if cfg["type"] == "single":
        if _in_window(now_t, reg_open, reg_close):
            result["is_open"]       = True
            result["session_type"]  = "regular"
            result["state"]         = _classify_regular_phase(now, now_t, reg_open, reg_close, result)
            _fill_timing(result, now, reg_open, reg_close)
        elif now_t < reg_open:
            result["state"] = "Pre-Market"
        else:
            result["state"] = "After Hours"
        return result

    # ── Split-session (CME Corn / Wheat) ─────────────────
    ovn_open  = time(*cfg["overnight"]["open"])
    ovn_close = time(*cfg["overnight"]["close"])

    in_overnight = _in_window(now_t, ovn_open, ovn_close)
    in_regular   = _in_window(now_t, reg_open, reg_close)

    if in_overnight:
        result["is_open"]                  = True
        result["session_type"]             = "overnight"
        result["overnight_range_context"]  = True
        _fill_timing(result, now, ovn_open, ovn_close)
        # Phase within overnight
        mins_in = result["minutes_open"] or 0
        if mins_in < 15:
            result["state"] = "Overnight Open"
        elif result["minutes_to_close"] and result["minutes_to_close"] < 15:
            result["state"] = "Overnight Close"
        else:
            result["state"] = "Overnight Session"

    elif in_regular:
        result["is_open"]       = True
        result["session_type"]  = "regular"
        # Overnight range context — sweep risk at regular open
        result["overnight_range_context"] = True
        result["state"] = _classify_regular_phase(now, now_t, reg_open, reg_close, result)
        _fill_timing(result, now, reg_open, reg_close)

    elif ovn_close <= now_t < reg_open:
        # Break between overnight close and regular open
        result["state"] = "Pre-Market (Break)"

    elif now_t < ovn_open:
        result["state"] = "Pre-Market"

    else:
        result["state"] = "After Hours"

    return result


def _classify_regular_phase(
    now: datetime,
    now_t: time,
    reg_open: time,
    reg_close: time,
    result: dict
) -> str:
    """Fine-grained M5-oriented phase within a regular session."""
    open_dt  = datetime.combine(now.date(), reg_open,  tzinfo=now.tzinfo)
    close_dt = datetime.combine(now.date(), reg_close, tzinfo=now.tzinfo)

    mins_in    = int((now - open_dt).total_seconds() / 60)
    mins_left  = int((close_dt - now).total_seconds() / 60)

    result["minutes_open"]     = mins_in
    result["minutes_to_close"] = mins_left

    if mins_in < 15:
        return "High Volatility Open"    # ← first 15 min: wide spreads, sweep risk
    if mins_in < 60:
        return "Opening Session"
    if mins_left < 15:
        return "Pre-Close"               # ← last 15 min: liquidity thins, spreads widen
    if mins_left < 60:
        return "Closing Session"

    # Middle of session — classify by thirds
    total_mins = int((close_dt - open_dt).total_seconds() / 60)
    third = total_mins // 3
    if mins_in < third:
        return "Morning Session"
    if mins_in < third * 2:
        return "Mid Session"
    return "Afternoon Session"


def _fill_timing(result: dict, now: datetime, open_t: time, close_t: time):
    """Populate minutes_open / minutes_to_close from a window's bounds."""
    open_dt  = datetime.combine(now.date(), open_t,  tzinfo=now.tzinfo)
    close_dt = datetime.combine(now.date(), close_t, tzinfo=now.tzinfo)
    result["minutes_open"]     = max(0, int((now - open_dt).total_seconds() / 60))
    result["minutes_to_close"] = max(0, int((close_dt - now).total_seconds() / 60))