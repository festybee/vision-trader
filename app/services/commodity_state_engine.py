"""
commodity_state_engine.py
────────────────────────────────────────────────────────────────
Full market state for commodities using M5 candles.

Completely isolated from the forex engines — no shared imports
beyond market_data.py (the TwelveData fetcher) and the commodity
session engine. Forex engines are never imported here.

Key design choices for M5 commodity trading:
  - Trend:      EMA8 vs EMA21 on M5 candles (momentum-appropriate)
  - Volatility: ATR(14) on M5 vs its own 50-candle average
  - ADR:        Built from M5 candles today vs 14-day daily average
  - Overnight:  CME overnight high/low treated like Asian range for forex
                (swept at regular open = reversal signal)
  - Tick value: Shown alongside ADR so trader can size correctly
"""
from datetime import datetime
from zoneinfo import ZoneInfo
from app.services.market_data import get_time_series
from app.services.commodity_session_engine import get_commodity_session_state
from app.core.config import COMMODITY_SESSIONS, get_commodity_api_symbol, LONDON_TIMEZONE
from app.services.yahoo_commodity_data import get_yahoo_candles, is_yahoo_symbol


def _get_candles(symbol: str, interval: str, outputsize: int) -> list:
    """
    Unified candle fetcher for commodities.
    Routes to Yahoo Finance for KC1/C_1/W_1 symbols (not on TwelveData Grow plan).
    Falls back to TwelveData for any other symbol.
    Never raises — returns [] on failure so the engine degrades gracefully.
    """
    api_sym = get_commodity_api_symbol(symbol)
    if is_yahoo_symbol(api_sym):
        return get_yahoo_candles(api_sym, interval, outputsize)
    try:
        return get_time_series(api_sym, interval, outputsize)
    except Exception:
        return []


def _safe_m5(symbol: str, outputsize: int) -> list:
    """Convenience wrapper for M5 candles."""
    return _get_candles(symbol, "5min", outputsize)


# ── Helpers ───────────────────────────────────────────────────

def _to_float(candles: list, field: str) -> list[float]:
    return [float(c[field]) for c in candles]


def _ema(values: list[float], period: int) -> list[float]:
    """Simple EMA calculation over a list of floats (oldest → newest)."""
    if len(values) < period:
        return []
    k   = 2 / (period + 1)
    ema = [sum(values[:period]) / period]
    for v in values[period:]:
        ema.append(v * k + ema[-1] * (1 - k))
    return ema


# ── ADR (14-day daily average) ────────────────────────────────

def _daily_adr(symbol: str, period: int = 14) -> float:
    """Average of completed daily ranges over last N days."""
    daily = _get_candles(symbol, "1day", period + 1)
    completed = daily[1:period + 1]
    if not completed:
        return 0.0
    return sum(float(c["high"]) - float(c["low"]) for c in completed) / len(completed)


def _today_range_m5(symbol: str) -> tuple[float, float, float]:
    """
    Today's high, low and range from M5 candles in London time.
    Returns (day_high, day_low, day_range).
    """
    london_tz   = ZoneInfo(LONDON_TIMEZONE)
    now         = datetime.now(london_tz)
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)

    m5_data = _safe_m5(symbol, 200)  # ~16h of M5 candles
    highs, lows = [], []

    for c in m5_data:
        ct = datetime.strptime(c["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=london_tz)
        if start_of_day <= ct <= now:
            highs.append(float(c["high"]))
            lows.append(float(c["low"]))

    if not highs:
        return 0.0, 0.0, 0.0

    dh = max(highs)
    dl = min(lows)
    return round(dh, 4), round(dl, 4), round(dh - dl, 4)


def _adr_percent(symbol: str) -> float:
    adr = _daily_adr(symbol)
    _, _, day_range = _today_range_m5(symbol)
    if adr == 0:
        return 0.0
    return round((day_range / adr) * 100, 1)


def _adr_ticks(adr_value: float, symbol: str) -> int:
    """Convert ADR in price units to number of ticks."""
    cfg = COMMODITY_SESSIONS.get(symbol, {})
    tick = cfg.get("tick_size", 1)
    if tick == 0:
        return 0
    return int(round(adr_value / tick))


# ── Overnight range (CME only) ────────────────────────────────

def _get_overnight_range(symbol: str) -> dict | None:
    """
    For CME split-session commodities: calculates the overnight
    session high and low from M5 data (01:00–07:45 London).
    Used to detect overnight range sweeps at the regular open.
    """
    cfg = COMMODITY_SESSIONS.get(symbol)
    if not cfg or cfg["type"] != "split":
        return None

    london_tz  = ZoneInfo(LONDON_TIMEZONE)
    now        = datetime.now(london_tz)
    ovn_open   = now.replace(hour=cfg["overnight"]["open"][0],
                             minute=cfg["overnight"]["open"][1],
                             second=0, microsecond=0)
    ovn_close  = now.replace(hour=cfg["overnight"]["close"][0],
                             minute=cfg["overnight"]["close"][1],
                             second=0, microsecond=0)

    m5_data = _safe_m5(symbol, 200)
    highs, lows = [], []

    for c in m5_data:
        ct = datetime.strptime(c["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=london_tz)
        if ovn_open <= ct < ovn_close:
            highs.append(float(c["high"]))
            lows.append(float(c["low"]))

    if not highs:
        return None

    oh = max(highs)
    ol = min(lows)
    return {
        "overnight_high":  round(oh, 4),
        "overnight_low":   round(ol, 4),
        "overnight_range": round(oh - ol, 4)
    }


# ── Overnight sweep detection ────────────────────────────────

def _detect_overnight_sweep(symbol: str, current_price: float,
                            overnight: dict | None) -> dict:
    """
    Checks if the regular-session open has swept the overnight high or low.
    Looks at the last 6 M5 candles (30 minutes).
    Similar concept to forex Asian range sweep.
    """
    if not overnight:
        return {"event": "No Overnight Data", "stale": True}

    m5 = _safe_m5(symbol, 6)
    oh = overnight["overnight_high"]
    ol = overnight["overnight_low"]

    swept_high  = any(float(c["high"])  > oh for c in m5)
    swept_low   = any(float(c["low"])   < ol for c in m5)

    if swept_high and swept_low:
        event = "Both Levels Swept"
    elif swept_high:
        event = "Overnight High Swept"   # → Bearish reversal bias
    elif swept_low:
        event = "Overnight Low Swept"    # → Bullish reversal bias
    else:
        event = "No Sweep"

    return {"event": event, "stale": False}


# ── Trend — EMA8 vs EMA21 on M5 ─────────────────────────────

def _detect_trend_m5(symbol: str) -> dict:
    """
    EMA8 vs EMA21 on M5 candles.
    Also checks slope of EMA8 over last 3 candles for momentum.
    Returns: direction, strength, ema8_last, ema21_last
    """
    m5 = _safe_m5(symbol, 80)  # need 80 for EMA21 warmup
    if len(m5) < 25:
        return {"direction": "Neutral", "strength": "Insufficient Data",
                "ema8": None, "ema21": None}

    closes   = list(reversed(_to_float(m5, "close")))  # oldest → newest
    ema8_ser  = _ema(closes, 8)
    ema21_ser = _ema(closes, 21)

    if not ema8_ser or not ema21_ser:
        return {"direction": "Neutral", "strength": "Insufficient Data",
                "ema8": None, "ema21": None}

    ema8_now  = ema8_ser[-1]
    ema21_now = ema21_ser[-1]
    ema8_prev = ema8_ser[-4] if len(ema8_ser) >= 4 else ema8_ser[0]

    # Direction from crossover
    if ema8_now > ema21_now:
        direction = "Bullish"
    elif ema8_now < ema21_now:
        direction = "Bearish"
    else:
        direction = "Neutral"

    # Strength from EMA8 slope (3-candle change relative to price)
    slope_pct = abs(ema8_now - ema8_prev) / ema8_prev * 100 if ema8_prev else 0
    if slope_pct > 0.3:
        strength = "Strong"
    elif slope_pct > 0.1:
        strength = "Moderate"
    else:
        strength = "Weak"
        if direction != "Neutral":
            direction = "Neutral"   # flat EMA = no real trend

    return {
        "direction": direction,
        "strength":  strength,
        "ema8":      round(ema8_now, 4),
        "ema21":     round(ema21_now, 4)
    }


# ── Volatility — ATR(14) on M5 ───────────────────────────────

def _detect_volatility_m5(symbol: str) -> dict:
    """
    ATR(14) on M5 vs 50-candle ATR average.
    Returns state + current ATR value for display.
    """
    m5 = _safe_m5(symbol, 65)
    if len(m5) < 20:
        return {"state": "Insufficient Data", "atr_m5": None}

    candles = list(reversed(m5))  # oldest → newest

    # True range for each candle
    tr_values = []
    for i in range(1, len(candles)):
        high  = float(candles[i]["high"])
        low   = float(candles[i]["low"])
        prev_close = float(candles[i - 1]["close"])
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        tr_values.append(tr)

    if len(tr_values) < 14:
        return {"state": "Insufficient Data", "atr_m5": None}

    # ATR(14) — latest
    atr14   = sum(tr_values[-14:]) / 14
    # Baseline — average of last 50 TR values
    baseline = sum(tr_values[-50:]) / min(50, len(tr_values))

    if atr14 > baseline * 1.5:
        state = "Expanding"
    elif atr14 < baseline * 0.6:
        state = "Contracting"
    else:
        state = "Normal"

    return {
        "state":  state,
        "atr_m5": round(atr14, 4)
    }


# ── Previous day levels ───────────────────────────────────────

def _prev_day_levels(symbol: str) -> dict | None:
    daily = _get_candles(symbol, "1day", 3)
    if len(daily) < 2:
        return None
    prev = daily[1]
    return {
        "prev_day_high": float(prev["high"]),
        "prev_day_low":  float(prev["low"])
    }


def _price_vs_prev_day(price: float, prev: dict | None) -> str:
    if not prev:
        return "No Data"
    if price > prev["prev_day_high"]:
        return "Above Prev Day High"
    if price < prev["prev_day_low"]:
        return "Below Prev Day Low"
    return "Inside Prev Day Range"


# ── Guidance ──────────────────────────────────────────────────

def _generate_guidance(symbol: str, session: dict, adr_pct: float,
                       trend: dict, volatility: dict,
                       overnight_sweep: dict | None,
                       price_context: str) -> dict:
    is_open   = session["is_open"]
    state     = session["state"]
    direction = trend["direction"]
    strength  = trend["strength"]
    vol_state = volatility["state"]
    atr_m5    = volatility.get("atr_m5")
    cfg       = COMMODITY_SESSIONS.get(symbol, {})
    tick_val  = cfg.get("tick_value")
    tick_size = cfg.get("tick_size")
    unit      = cfg.get("unit", "")

    # Tick context string for display
    tick_ctx = ""
    if atr_m5 and tick_size and tick_val:
        ticks_per_candle = round(atr_m5 / tick_size)
        dollar_per_candle = round(ticks_per_candle * tick_val, 2)
        tick_ctx = f"Avg M5 candle = {ticks_per_candle} ticks (${dollar_per_candle}/contract)."

    # Closed / off-hours
    if not is_open:
        return {
            "summary":    f"Exchange {state}. No active price discovery.",
            "risk_level": "High",
            "bias":       "Neutral",
            "note":       f"Regular session: {session['open_time']}–{session['close_time']} London time."
        }

    # High volatility open — warn regardless of trend
    if state == "High Volatility Open":
        return {
            "summary":    f"First 15 minutes of {session['exchange']} regular session. Spreads are wide, fills can be poor. Wait for the initial sweep to complete before entering.",
            "risk_level": "High",
            "bias":       "Wait",
            "note":       tick_ctx
        }

    # Pre-close — avoid new positions
    if state == "Pre-Close":
        return {
            "summary":    "Within 15 minutes of session close. Liquidity is thinning. Avoid new entries — manage open positions only.",
            "risk_level": "Elevated",
            "bias":       "Avoid",
            "note":       tick_ctx
        }

    # ADR risk
    if adr_pct > 90:
        risk = "High"
    elif adr_pct > 70:
        risk = "Elevated"
    elif vol_state == "Expanding":
        risk = "Elevated"
    else:
        risk = "Moderate" if adr_pct > 40 else "Low"

    # Overnight sweep context (CME only)
    sweep_note = ""
    bias = direction
    if overnight_sweep:
        ev = overnight_sweep.get("event", "")
        if ev == "Overnight High Swept":
            sweep_note = "Overnight high swept at regular open — bearish reversal bias."
            if direction == "Bullish":
                sweep_note += " Trend and sweep conflict — caution."
                bias = "Conflicted"
            else:
                bias = "Sell Bias"
        elif ev == "Overnight Low Swept":
            sweep_note = "Overnight low swept at regular open — bullish reversal bias."
            if direction == "Bearish":
                sweep_note += " Trend and sweep conflict — caution."
                bias = "Conflicted"
            else:
                bias = "Buy Bias"
        elif ev == "Both Levels Swept":
            sweep_note = "Both overnight levels swept — high volatility, wait for direction to establish."
            bias = "Wait"

    # Main summary
    if direction == "Neutral":
        summary = f"{state} — EMA8/21 flat, no clear trend. {price_context}. Wait for a directional setup."
    else:
        chase_warn = " ADR >70%% used — avoid chasing, look for pullbacks." if adr_pct > 70 else ""
        summary = (
            f"{state} — {strength.lower()} {direction.lower()} momentum on M5. "
            f"{price_context}.{chase_warn}"
        )

    notes = [n for n in [sweep_note, tick_ctx] if n]

    return {
        "summary":    summary,
        "risk_level": risk,
        "bias":       bias,
        "note":       " ".join(notes)
    }


# ── Public API ────────────────────────────────────────────────

def get_commodity_preview(symbol: str) -> dict:
    """Free tier — session state, ADR %, price only. Everything else locked."""
    session = get_commodity_session_state(symbol)

    # Closed = weekend, or exchange not in an active session window right now
    if not session.get("is_open", False):
        return {
            "symbol":       symbol,
            "market_type":  "commodity",
            "market_closed": True,
            "session":      session   # still return session so dashboard can show next open time
        }

    adr_val = round(_daily_adr(symbol), 2)
    adr_pct = _adr_percent(symbol)
    m5      = _safe_m5(symbol, 1)

    # Fall back to daily candle for price if M5 unavailable
    if not m5:
        daily_p = _get_candles(symbol, "1day", 1)
        if not daily_p:
            return {"symbol": symbol, "market_type": "commodity", "market_closed": True, "session": session}
        m5 = daily_p
    latest  = m5[0]

    return {
        "symbol":      symbol,
        "market_type": "commodity",
        "locked":      True,
        "session":     session,
        "price":       {
            "close": float(latest["close"]),
            "time":  latest["datetime"]
        },
        "range": {
            "adr_percent_used": adr_pct,
            "adr_value":        adr_val,
            "unit":             session["unit"],
            "tick_value":       session["tick_value"],
            "tick_size":        session["tick_size"]
        },
        "trend":      None,
        "volatility": None,
        "guidance":   None
    }


def get_commodity_state(symbol: str) -> dict:
    """Pro tier — full M5 commodity analysis."""
    session = get_commodity_session_state(symbol)

    if not session.get("is_open", False):
        return {
            "symbol":        symbol,
            "market_type":   "commodity",
            "market_closed":  True,
            "session":       session
        }

    adr_val   = round(_daily_adr(symbol), 2)
    adr_pct   = _adr_percent(symbol)
    adr_ticks = _adr_ticks(adr_val, symbol)

    m5 = _safe_m5(symbol, 5)

    # Fall back to daily candle for price if M5 unavailable
    if not m5:
        daily_p = _get_candles(symbol, "1day", 1)
        if not daily_p:
            return {"symbol": symbol, "market_type": "commodity", "market_closed": True, "session": session}
        m5 = daily_p

    latest_candle  = m5[0]
    latest_price   = float(latest_candle["close"])

    day_high, day_low, day_range = _today_range_m5(symbol)
    overnight      = _get_overnight_range(symbol)
    ovn_sweep      = _detect_overnight_sweep(symbol, latest_price, overnight) if overnight else None
    prev_levels    = _prev_day_levels(symbol)
    trend          = _detect_trend_m5(symbol)
    volatility     = _detect_volatility_m5(symbol)
    price_context  = _price_vs_prev_day(latest_price, prev_levels)

    guidance = _generate_guidance(
        symbol, session, adr_pct, trend,
        volatility, ovn_sweep, price_context
    )

    return {
        "symbol":      symbol,
        "market_type": "commodity",
        "session":     session,
        "price": {
            "close":       latest_price,
            "time":        latest_candle["datetime"],
            "vs_prev_day": price_context
        },
        "range": {
            "adr_value":        adr_val,
            "adr_ticks":        adr_ticks,
            "adr_percent_used": adr_pct,
            "unit":             session["unit"],
            "tick_size":        session["tick_size"],
            "tick_value":       session["tick_value"],
            "day_high":         day_high,
            "day_low":          day_low,
            "day_range":        day_range,
            "prev_day_high":    prev_levels["prev_day_high"] if prev_levels else None,
            "prev_day_low":     prev_levels["prev_day_low"]  if prev_levels else None
        },
        "overnight":  overnight,
        "ovn_sweep":  ovn_sweep,
        "trend":      trend,
        "volatility": volatility,
        "guidance":   guidance
    }