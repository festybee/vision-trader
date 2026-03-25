"""
prev_day_engine.py
──────────────────────────────────────────────────────────────────────────────
Previous Day High / Low retest engine.

Signal logic:
  Price revisits Previous Day High (PDH) with a sweep + close-back → SELL
  Price revisits Previous Day Low  (PDL) with a sweep + close-back → BUY

Targets:
  TP1 = previous day midpoint (50% of PDH–PDL range)
  TP2 = opposite extreme (PDL for sell, PDH for buy)

All fail conditions are evaluated before a signal is returned. If any
fail condition is true, the function returns a suppressed result with
a reason so the caller knows exactly why no signal fired.

Fail conditions (each kills the signal):
  1. TRENDING DAY — daily open is beyond PDH (for buys) or below PDL (for sells).
     Price is already extending, not ranging. Fading is wrong.
  2. ADR CONSUMED — today has already used >65% of the average daily range.
     Not enough room left to reach TP1 (midpoint).
  3. NO SWEEP REJECTION — price touched PDH/PDL but closed beyond it
     (breakout) not back inside (rejection). Only rejections are valid.
  4. STALE LEVEL — the touch happened more than 2 H1 candles ago.
     The setup has already played out.
  5. RANGE TOO NARROW — previous day range < 20 pips. On low-volatility days
     the ADR midpoint is too close for a meaningful RR.
  6. PREMIUM / DISCOUNT CONFLICT — for buys, price must be in discount
     (below the midpoint of the previous day range). For sells, price must
     be in premium (above midpoint). Buying premium or selling discount
     means trading against the institutional direction for that level.
  7. DAILY BIAS CONFLICT — if today's price is above the daily open, daily
     bias is bullish. Sell signals against a bullish daily bias are suppressed.
     If below daily open, buy signals against a bearish daily bias are suppressed.
     Exception: if the signal IS the daily bias fade (PDH retest in a day
     that opened below PDH), it is allowed through.
"""

import logging
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from app.services.market_data import get_time_series
from app.core.config import LONDON_TIMEZONE, SL_MIN_PIPS

logger = logging.getLogger(__name__)


# ── Configuration ─────────────────────────────────────────────────────────────

PDH_PDL_TOUCH_PIPS   = 3     # how close price must get to PDH/PDL to count as a test
SWEEP_BUFFER_PIPS    = 2     # how far beyond PDH/PDL the wick must go to be a sweep
STALE_CANDLES        = 2     # reject touches older than this many H1 candles
MIN_RANGE_PIPS       = 25    # minimum PDH-PDL range — below this, RR collapses
ADR_CONSUMED_PCT     = 65    # if today already used this % of ADR, no signal
SL_BUFFER_PIPS       = 5     # pips beyond the wick to the SL — minimum pip floor applied on top


# ── Helpers ───────────────────────────────────────────────────────────────────

def _pip(symbol: str) -> float:
    return 0.01 if "JPY" in symbol else 0.0001


def _pips(diff: float, symbol: str) -> float:
    return round(abs(diff) / _pip(symbol), 1)


def _fmt(price: float, symbol: str) -> str:
    if price is None:
        return "—"
    return f"{price:.3f}" if "JPY" in symbol else f"{price:.5f}"


def _suppressed(reason: str) -> dict:
    """Standard suppressed result with explanation."""
    return {
        "available":   False,
        "suppressed":  True,
        "reason":      reason,
        "signal":      None,
        "entry":       None,
        "stop_loss":   None,
        "tp1":         None,
        "tp2":         None,
        "sl_pips":     None,
        "tp1_pips":    None,
        "tp2_pips":    None,
        "rr_tp1":      None,
        "rr_tp2":      None,
        "pdh":         None,
        "pdl":         None,
        "pd_mid":      None,
        "daily_open":  None,
        "touch_type":  None,
        "candles_ago": None,
    }


# ── Daily open ────────────────────────────────────────────────────────────────

def _get_daily_open(symbol: str) -> float | None:
    """
    Return today's daily open price in London time.
    Uses the first H1 candle of today (00:00 London).
    """
    try:
        london_tz    = ZoneInfo(LONDON_TIMEZONE)
        now_london   = datetime.now(timezone.utc).astimezone(london_tz)
        start_of_day = now_london.replace(hour=0, minute=0, second=0, microsecond=0)

        # Fetch enough candles to cover since midnight
        h1_data = get_time_series(symbol, "1h", 30)

        for candle in reversed(h1_data):
            ct = datetime.fromisoformat(candle["datetime"]).replace(tzinfo=london_tz)
            if ct >= start_of_day:
                return float(candle["open"])

        return None
    except Exception as e:
        logger.warning(f"Could not get daily open for {symbol}: {e}")
        return None


# ── Today's high/low so far ───────────────────────────────────────────────────

def _get_today_range(symbol: str) -> tuple[float, float] | None:
    """Return (today_high, today_low) from H1 candles since London midnight."""
    try:
        london_tz    = ZoneInfo(LONDON_TIMEZONE)
        now_london   = datetime.now(timezone.utc).astimezone(london_tz)
        start_of_day = now_london.replace(hour=0, minute=0, second=0, microsecond=0)

        h1_data = get_time_series(symbol, "1h", 30)
        highs, lows = [], []

        for candle in h1_data:
            ct = datetime.fromisoformat(candle["datetime"]).replace(tzinfo=london_tz)
            if ct >= start_of_day:
                highs.append(float(candle["high"]))
                lows.append(float(candle["low"]))

        if not highs:
            return None
        return max(highs), min(lows)
    except Exception:
        return None


# ── Core detector ─────────────────────────────────────────────────────────────

def detect_prev_day_signal(
    symbol:      str,
    adr_pips:    float,
    adr_percent: float,
) -> dict:
    """
    Scan recent H1 candles for a PDH or PDL retest with rejection.
    All fail conditions are checked — if any fire, a suppressed dict is returned.

    Returns a signal dict with available=True if all conditions pass,
    or available=False with a reason if suppressed.
    """
    pip = _pip(symbol)

    # ── Fetch data ────────────────────────────────────────────────────────────
    try:
        daily_data = get_time_series(symbol, "1day", 3)
        h1_data    = get_time_series(symbol, "1h",   10)
    except Exception as e:
        return _suppressed(f"Data unavailable: {e}")

    if len(daily_data) < 2 or not h1_data:
        return _suppressed("Insufficient data")

    # Previous day candle is index 1 (index 0 = today's forming candle)
    prev_day   = daily_data[1]
    pdh        = float(prev_day["high"])
    pdl        = float(prev_day["low"])
    pd_range   = pdh - pdl
    pd_mid     = pdl + pd_range / 2
    pd_range_p = _pips(pd_range, symbol)

    # Today's daily open
    daily_open = _get_daily_open(symbol)

    # ── FAIL 1: Range too narrow ──────────────────────────────────────────────
    if pd_range_p < MIN_RANGE_PIPS:
        return _suppressed(
            f"Previous day range too narrow ({pd_range_p:.0f}p < {MIN_RANGE_PIPS}p) — RR collapses"
        )

    # ── FAIL 2: ADR already consumed ─────────────────────────────────────────
    if adr_percent >= ADR_CONSUMED_PCT:
        return _suppressed(
            f"ADR {adr_percent:.0f}% consumed — not enough range to reach TP1"
        )

    # ── Scan H1 candles for PDH / PDL touches ────────────────────────────────
    touch_type   = None   # "pdh" or "pdl"
    candles_ago  = None
    sweep_high   = None   # wick extreme on a PDH sweep
    sweep_low    = None   # wick extreme on a PDL sweep
    confirmed    = False  # close-back confirmation

    touch_buf  = PDH_PDL_TOUCH_PIPS * pip
    sweep_buf  = SWEEP_BUFFER_PIPS  * pip

    for i, candle in enumerate(h1_data):
        high  = float(candle["high"])
        low   = float(candle["low"])
        close = float(candle["close"])
        open_ = float(candle["open"])

        # ── PDH test ─────────────────────────────────────────────────────────
        # Price must wick into or above PDH zone
        if high >= pdh - touch_buf:
            # Is this a sweep (wick above) or clean test (just touched)?
            is_sweep = high > pdh + sweep_buf

            # Rejection: close must be back BELOW PDH
            close_back = close < pdh

            if close_back:
                touch_type  = "pdh"
                candles_ago = i
                sweep_high  = high
                confirmed   = True
                break
            elif is_sweep and i > 0:
                # Check next candle (i-1, newer) for close-back
                prev_close = float(h1_data[i - 1]["close"])
                if prev_close < pdh:
                    touch_type  = "pdh"
                    candles_ago = i
                    sweep_high  = high
                    confirmed   = True
                    break

        # ── PDL test ─────────────────────────────────────────────────────────
        if low <= pdl + touch_buf:
            is_sweep  = low < pdl - sweep_buf
            close_back = close > pdl

            if close_back:
                touch_type  = "pdl"
                candles_ago = i
                sweep_low   = low
                confirmed   = True
                break
            elif is_sweep and i > 0:
                prev_close = float(h1_data[i - 1]["close"])
                if prev_close > pdl:
                    touch_type  = "pdl"
                    candles_ago = i
                    sweep_low   = low
                    confirmed   = True
                    break

    # ── No touch found ────────────────────────────────────────────────────────
    if touch_type is None:
        result = _suppressed("No PDH/PDL test in lookback window")
        result.update({"pdh": pdh, "pdl": pdl, "pd_mid": pd_mid,
                        "daily_open": daily_open, "available": False})
        return result

    # ── FAIL 3: Not confirmed ─────────────────────────────────────────────────
    if not confirmed:
        return _suppressed("Touch detected but no close-back confirmation — may be a breakout")

    # ── FAIL 4: Stale touch ───────────────────────────────────────────────────
    if candles_ago > STALE_CANDLES:
        return _suppressed(
            f"Touch was {candles_ago} candles ago — stale, setup already played out"
        )

    # ── Determine signal direction ────────────────────────────────────────────
    direction = "SELL" if touch_type == "pdh" else "BUY"

    # ── FAIL 5: Daily bias conflict ───────────────────────────────────────────
    if daily_open is not None:
        current_price = float(h1_data[0]["close"])
        daily_bias_bullish = current_price > daily_open
        daily_bias_bearish = current_price < daily_open

        if direction == "SELL" and daily_bias_bullish:
            # Selling at PDH but daily bias is bullish — price opened below PDH
            # and has been rising all day. This is a trending day, not a fade.
            # Exception: if daily open is above PDH, we're extended = fade allowed
            if daily_open < pdh:
                return _suppressed(
                    "Daily bias is bullish (price above daily open) — "
                    "selling PDH into an up-trending day is counter-trend"
                )

        if direction == "BUY" and daily_bias_bearish:
            if daily_open > pdl:
                return _suppressed(
                    "Daily bias is bearish (price below daily open) — "
                    "buying PDL into a down-trending day is counter-trend"
                )

    # ── FAIL 6: Trending day (daily open beyond the level) ───────────────────
    if daily_open is not None:
        if direction == "SELL" and daily_open > pdh:
            return _suppressed(
                f"Trending day — daily open ({_fmt(daily_open, symbol)}) is above PDH "
                f"({_fmt(pdh, symbol)}). Price is extending, not ranging."
            )
        if direction == "BUY" and daily_open < pdl:
            return _suppressed(
                f"Trending day — daily open ({_fmt(daily_open, symbol)}) is below PDL "
                f"({_fmt(pdl, symbol)}). Price is extending, not ranging."
            )

    # ── FAIL 7: Premium / discount conflict ──────────────────────────────────
    current_price = float(h1_data[0]["close"])
    in_premium  = current_price > pd_mid
    in_discount = current_price < pd_mid

    if direction == "BUY" and in_premium:
        return _suppressed(
            f"Price in premium (above PDH/PDL midpoint {_fmt(pd_mid, symbol)}) — "
            f"only buy in discount. Institutional sellers active here."
        )
    if direction == "SELL" and in_discount:
        return _suppressed(
            f"Price in discount (below PDH/PDL midpoint {_fmt(pd_mid, symbol)}) — "
            f"only sell in premium. Institutional buyers active here."
        )

    # ── All checks passed — build signal ─────────────────────────────────────
    # SL minimum pip floor — same logic as the sweep engine
    # JPY pairs need wider stops (spreads + volatility), non-JPY 10p floor
    # Symbol-specific overrides from SL_MIN_PIPS take highest priority
    if symbol in SL_MIN_PIPS:
        min_sl_pips = SL_MIN_PIPS[symbol]
    elif "JPY" in symbol:
        min_sl_pips = 15
    else:
        min_sl_pips = 10

    min_sl_price = min_sl_pips * pip
    sl_buf_price = SL_BUFFER_PIPS * pip

    if direction == "SELL":
        entry       = pdh
        wick_sl     = (sweep_high or pdh) + sl_buf_price       # SL above the wick
        floor_sl    = entry + min_sl_price                      # minimum pip floor
        sl          = max(wick_sl, floor_sl)                    # whichever is wider
        tp1         = pd_mid
        tp2         = pdl
    else:
        entry       = pdl
        wick_sl     = (sweep_low or pdl) - sl_buf_price        # SL below the wick
        floor_sl    = entry - min_sl_price                      # minimum pip floor
        sl          = min(wick_sl, floor_sl)                    # whichever is wider (further from entry)
        tp1         = pd_mid
        tp2         = pdh

    sl_p   = _pips(abs(entry - sl),   symbol)
    tp1_p  = _pips(abs(tp1   - entry), symbol)
    tp2_p  = _pips(abs(tp2   - entry), symbol)
    rr_tp1 = round(tp1_p / sl_p, 1) if sl_p else None
    rr_tp2 = round(tp2_p / sl_p, 1) if sl_p else None

    # Final RR gate — must be worth taking
    if rr_tp1 is not None and rr_tp1 < 1.5:
        return _suppressed(
            f"RR to TP1 (midpoint) is only {rr_tp1}:1 — minimum 1.5 required. "
            f"Previous day range may be too narrow for today's volatility."
        )

    touch_label = "PDH sweep + rejection" if touch_type == "pdh" else "PDL sweep + rejection"

    logger.info(
        f"PDL/PDH signal: {symbol} {direction} | "
        f"Entry {_fmt(entry, symbol)} SL {_fmt(sl, symbol)} "
        f"TP1 {_fmt(tp1, symbol)} TP2 {_fmt(tp2, symbol)} | "
        f"RR {rr_tp1}:{rr_tp2} | touch {candles_ago}c ago"
    )

    return {
        "available":   True,
        "suppressed":  False,
        "reason":      None,
        "signal":      direction,
        "touch_type":  touch_label,
        "candles_ago": candles_ago,
        "entry":       _fmt(entry, symbol),
        "stop_loss":   _fmt(sl,    symbol),
        "tp1":         _fmt(tp1,   symbol),
        "tp2":         _fmt(tp2,   symbol),
        "sl_pips":     sl_p,
        "tp1_pips":    tp1_p,
        "tp2_pips":    tp2_p,
        "rr_tp1":      rr_tp1,
        "rr_tp2":      rr_tp2,
        "pdh":         _fmt(pdh,     symbol),
        "pdl":         _fmt(pdl,     symbol),
        "pd_mid":      _fmt(pd_mid,  symbol),
        "daily_open":  _fmt(daily_open, symbol) if daily_open else "—",
        "entry_type":  "Limit — wait for price to return to level",
        "direction":   direction,
    }