from app.core.config import ATR_SL_MULTIPLIER, SL_MIN_PIPS, MIN_RR_THRESHOLD

def _pip_size(symbol: str) -> float:
    return 0.01 if "JPY" in symbol else 0.0001


def _fmt(price: float, symbol: str) -> str:
    if price is None:
        return "—"
    return f"{price:.3f}" if "JPY" in symbol else f"{price:.5f}"


def _pips(price_diff: float, symbol: str) -> float:
    return round(abs(price_diff) / _pip_size(symbol), 1)


def calculate_tp_sl(
    bias: str,
    symbol: str,
    current_price: float,
    asian_high: float,
    asian_low: float,
    prev_day_high: float,
    prev_day_low: float,
    swept_level: float,
    adr_pips: float,
    adr_percent: float,
    atr: float = 0.0,
) -> dict | None:
    if not all([current_price, asian_high, asian_low]):
        return None

    pip = _pip_size(symbol)
    if symbol in SL_MIN_PIPS:
        min_pips = SL_MIN_PIPS[symbol]
    elif "JPY" in symbol:
        min_pips = 15
    else:
        min_pips = 10
    atr_sl   = atr * ATR_SL_MULTIPLIER if atr else 0
    fixed_sl = min_pips * pip
    sl_buf   = max(atr_sl, fixed_sl)

    result = {}

    if bias in ("Sell Bias", "Sell Bias — Liquidity Grabbed Above"):
        entry = swept_level if swept_level else asian_high
        sl    = entry + sl_buf
        tp1   = asian_low
        tp2   = prev_day_low if (prev_day_low and prev_day_low < tp1 and adr_percent < 85) else None

        result = {
            "direction":  "SELL",
            "entry_type": "Limit — wait for price to return to swept level",
            "entry":      _fmt(entry, symbol),
            "sl":         _fmt(sl, symbol),
            "tp1":        _fmt(tp1, symbol),
            "tp2":        _fmt(tp2, symbol) if tp2 else "—",
            "sl_pips":    _pips(sl - entry, symbol),
            "tp1_pips":   _pips(entry - tp1, symbol),
            "tp2_pips":   _pips(entry - tp2, symbol) if tp2 else None,
            "rr_tp1":     round(_pips(entry - tp1, symbol) / _pips(sl - entry, symbol), 1) if tp1 else None,
        }

    elif bias in ("Buy Bias", "Buy Bias — Liquidity Grabbed Below"):
        entry = swept_level if swept_level else asian_low
        sl    = entry - sl_buf
        tp1   = asian_high
        tp2   = prev_day_high if (prev_day_high and prev_day_high > tp1 and adr_percent < 85) else None

        result = {
            "direction":  "BUY",
            "entry_type": "Limit — wait for price to return to swept level",
            "entry":      _fmt(entry, symbol),
            "sl":         _fmt(sl, symbol),
            "tp1":        _fmt(tp1, symbol),
            "tp2":        _fmt(tp2, symbol) if tp2 else "—",
            "sl_pips":    _pips(entry - sl, symbol),
            "tp1_pips":   _pips(tp1 - entry, symbol),
            "tp2_pips":   _pips(tp2 - entry, symbol) if tp2 else None,
            "rr_tp1":     round(_pips(tp1 - entry, symbol) / _pips(entry - sl, symbol), 1) if tp1 else None,
        }

    elif "Sell Continuation" in bias:
        broken_level   = asian_low
        entry          = current_price
        sl             = broken_level + sl_buf
        remaining_pips = adr_pips * (1 - adr_percent / 100)
        tp1            = entry - (remaining_pips * 0.5 * pip)
        tp2            = prev_day_low if (prev_day_low and prev_day_low < tp1 and adr_percent < 85) else None

        result = {
            "direction":     "SELL",
            "entry_type":    "Market — breakout continuation",
            "entry_warning": "Verify current price before executing — continuation entry updates hourly",
            "entry":         _fmt(entry, symbol),
            "sl":            _fmt(sl, symbol),
            "tp1":           _fmt(tp1, symbol),
            "tp2":           _fmt(tp2, symbol) if tp2 else "—",
            "sl_pips":       _pips(sl - entry, symbol),
            "tp1_pips":      _pips(entry - tp1, symbol),
            "tp2_pips":      _pips(entry - tp2, symbol) if tp2 else None,
            "rr_tp1":        round(_pips(entry - tp1, symbol) / _pips(sl - entry, symbol), 1) if tp1 else None,
        }

    elif "Buy Continuation" in bias:
        broken_level   = asian_high
        entry          = current_price
        sl             = broken_level - sl_buf
        remaining_pips = adr_pips * (1 - adr_percent / 100)
        tp1            = entry + (remaining_pips * 0.5 * pip)
        tp2            = prev_day_high if (prev_day_high and prev_day_high > tp1 and adr_percent < 85) else None

        result = {
            "direction":     "BUY",
            "entry_type":    "Market — breakout continuation",
            "entry_warning": "Verify current price before executing — continuation entry updates hourly",
            "entry":         _fmt(entry, symbol),
            "sl":            _fmt(sl, symbol),
            "tp1":           _fmt(tp1, symbol),
            "tp2":           _fmt(tp2, symbol) if tp2 else "—",
            "sl_pips":       _pips(entry - sl, symbol),
            "tp1_pips":      _pips(tp1 - entry, symbol),
            "tp2_pips":      _pips(tp2 - entry, symbol) if tp2 else None,
            "rr_tp1":        round(_pips(tp1 - entry, symbol) / _pips(entry - sl, symbol), 1) if tp1 else None,
        }

    else:
        return None

    # Sanity check — TP1 must be within a reasonable distance of entry.
    # If RR > 20, the Asian range is almost certainly stale/corrupted data.
    # Suppress the signal rather than fire an absurd 2000+ pip target.
    rr = result.get("rr_tp1")
    if rr is not None and rr > 20:
        import logging
        logging.getLogger(__name__).warning(
            f"{symbol} TP sanity check failed — RR {rr} is unrealistic. "
            f"Asian range likely stale. Suppressing signal."
        )
        result["rr_warning"] = f"Signal suppressed — RR {rr} is unrealistic (Asian range may be stale)"
        result["suppressed"] = True
        return result

    if rr is not None and rr < MIN_RR_THRESHOLD:
        result["rr_warning"] = f"Setup suppressed — RR {rr} below minimum 1.5 threshold"
        result["suppressed"] = True
        return result

    if adr_percent > 85:
        result["adr_warning"] = f"ADR {adr_percent:.0f}% used — TP2 removed, reduced size recommended"
    elif adr_percent > 70:
        result["adr_warning"] = f"ADR {adr_percent:.0f}% used — consider partial position only"
    else:
        result["adr_warning"] = None

    return result


def generate_trader_guidance(
    session_state: str,
    liquidity_event: str,
    breakout: str,
    adr_percent: float,
    volatility_state: str,
    market_context: str,
    pair_profile: str = "london_ny",
    symbol: str = "",
    current_price: float = None,
    asian_high: float = None,
    asian_low: float = None,
    prev_day_high: float = None,
    prev_day_low: float = None,
    adr_pips: float = None,
    swept_level: float = None,
    sweep_stale: bool = False,
    breakout_stale: bool = False,
    sweep_confirmed: bool = False,
    sweep_candles_ago: int = None,
    atr: float = 0.0,
    trendline_signal: dict = None,
    prev_day_signal:  dict = None,
):
    summary = ""
    risk    = "Moderate"
    notes   = []

    is_asia_pair   = pair_profile == "asia_london_ny"
    no_trade_london = {"London Close", "NY Wind Down"}

    if session_state == "Asian Session":
        if is_asia_pair:
            summary = "Asian session — primary execution window for this pair."
            risk    = "Moderate"
            notes.append("Asian session is active for AUD/NZD pairs. Asian bank flow and regional data in play.")
        else:
            summary = "Asian session — no trade. Range building in progress."
            risk    = "Low"
            notes.append("London/NY pair — Asian session is setup only. Mark developing high and low for London breakout watch.")
            return {"summary": summary.strip(), "risk_level": risk, "note": " | ".join(notes), "no_trade": True, "levels": None, "trendline": None}

    elif session_state == "Pre-London":
        if is_asia_pair:
            summary = "Pre-London. Asian session still active for this pair."
            risk    = "Moderate"
            notes.append("Asian flow continuing. Watch for Asian range sweep before London open.")
        else:
            summary = "Pre-London — no trade. Asian range near completion."
            risk    = "Low"
            notes.append("Mark Asian high and low. Prepare for London open. No entries yet.")
            return {"summary": summary.strip(), "risk_level": risk, "note": " | ".join(notes), "no_trade": True, "levels": None, "trendline": None}

    elif session_state == "Sydney Open":
        if is_asia_pair:
            summary = "Sydney open — this pair is entering its primary session."
            risk    = "Low"
            notes.append("Spreads still widening. Wait for liquidity to build before entering.")
        else:
            summary = "Sydney open — no trade. Asian range formation beginning."
            risk    = "Low"
            notes.append("London/NY pair — observe only. Asian range will form over next 6 hours.")
            return {"summary": summary.strip(), "risk_level": risk, "note": " | ".join(notes), "no_trade": True, "levels": None, "trendline": None}

    elif session_state == "London Expansion":
        summary = "London expansion underway."
        has_sweep    = liquidity_event not in ("No Sweep", "No Data") and not sweep_stale
        has_breakout = breakout not in ("No Breakout", "No Data") and not breakout_stale

        # London Expansion quality gate — week 1 data shows 6% WR in this session.
        # Root cause: fake reversals. Price sweeps Asian level, closes back, engine
        # fires signal, but London continuation drives price further in original direction.
        # Require: sweep confirmed AND occurred within the last 1 candle (very fresh).
        # A sweep from 2+ candles ago in London Expansion has already played out.
        sweep_is_fresh = (
            sweep_confirmed
            and sweep_candles_ago is not None
            and sweep_candles_ago <= 1
        )
        if has_sweep and not sweep_is_fresh and not has_breakout:
            # Sweep exists but is not fresh enough — downgrade to observation only
            summary = "London expansion — sweep detected but setup not fresh."
            notes.append("Sweep confirmed but not within the last candle. Wait for a fresh entry trigger.")
            risk = "Low"
            return {
                "summary":    summary.strip(),
                "risk_level": risk,
                "note":       " | ".join(notes),
                "no_trade":   True,
                "levels":     None,
                "trendline":  None,
            }

        if has_sweep or has_breakout:
            risk = "High"
        elif volatility_state == "Contracting":
            risk = "Low"
        else:
            risk = "Moderate"
        if is_asia_pair:
            notes.append("London session active. Asian session flow may continue or reverse here.")
        else:
            notes.append(f"Primary session. High probability window for {symbol} setups." if symbol else "Primary session. High probability window.")

    elif session_state == "London Development":
        summary = "Mid-London consolidation phase."
        risk    = "Moderate"
        notes.append("Watch for liquidity sweeps before NY open.")

    elif session_state == "NY Expansion":
        summary = "NY session expansion — high probability window."
        has_sweep    = liquidity_event not in ("No Sweep", "No Data") and not sweep_stale
        has_breakout = breakout not in ("No Breakout", "No Data") and not breakout_stale
        if has_sweep or has_breakout:
            risk = "High"
        else:
            risk = "Moderate"
        notes.append("London-NY overlap. Strongest momentum of the day.")

    elif session_state == "London Close":
        summary = "London closing — avoid new entries."
        risk    = "Elevated"
        notes.append("Institutional positions being squared. False breakouts common.")
        return {"summary": summary.strip(), "risk_level": risk, "note": " | ".join(notes), "no_trade": True, "levels": None, "trendline": None}

    elif session_state == "NY Continuation":
        summary = "NY continuation phase."
        risk    = "Moderate"
        notes.append("Trend continuation possible. Watch for exhaustion signals.")

    elif session_state == "NY Wind Down":
        summary = "NY winding down — no trade."
        risk    = "Low"
        if is_asia_pair:
            notes.append("Asian session opens soon. Monitor for overnight setup forming.")
        else:
            notes.append("Liquidity thinning. Avoid late entries.")
        return {"summary": summary.strip(), "risk_level": risk, "note": " | ".join(notes), "no_trade": True, "levels": None, "trendline": None}

    if "Sell Bias" in market_context:
        summary += " Bias: SELL."
        notes.append(f"Institutional sell signal — {market_context}.")
    elif "Buy Bias" in market_context:
        summary += " Bias: BUY."
        notes.append(f"Institutional buy signal — {market_context}.")
    elif "Sell Continuation" in market_context:
        summary += " Bias: SELL continuation."
        notes.append("Breakout confirmed bearish — trend continuation setup.")
        if risk == "High":
            risk = "Elevated"
    elif "Buy Continuation" in market_context:
        summary += " Bias: BUY continuation."
        notes.append("Breakout confirmed bullish — trend continuation setup.")
        if risk == "High":
            risk = "Elevated"
    elif market_context == "Mean Reversion Risk":
        summary += " Caution: mean reversion risk."
        risk = "Elevated"
        notes.append("ADR exhausted. High risk of reversal — avoid chasing.")
    elif market_context == "Neutral — Await Confirmation":
        if liquidity_event not in ("No Sweep", "No Data") and not sweep_confirmed:
            notes.append("Sweep detected but not yet confirmed — wait for close-back inside range before entering.")
        else:
            notes.append("No clear bias. Wait for sweep or breakout confirmation.")

    if liquidity_event not in ("No Sweep", "No Data"):
        notes.append(f"Liquidity event: {liquidity_event}.")

    if breakout not in ("No Breakout", "No Data"):
        notes.append(f"London range {breakout.lower()} detected.")

    if adr_percent > 100:
        risk = "High"
        summary += " Daily range exhausted."
        notes.append("ADR exceeded — mean reversion likely, avoid momentum entries.")
    elif adr_percent > 80:
        has_directional_bias = any(b in market_context for b in (
            "Sell Bias", "Buy Bias", "Sell Continuation", "Buy Continuation"
        ))
        if not has_directional_bias and risk not in ("High", "Elevated"):
            risk = "Elevated"
        notes.append(f"ADR {adr_percent}% used — limited range remaining.")

    if volatility_state == "Contracting":
        notes.append("Volatility contracting — expect slower movement or breakout setup building.")
        if risk == "High":
            risk = "Elevated"
    elif volatility_state == "Expanding":
        notes.append("Volatility expanding — momentum move in progress.")
    elif volatility_state == "Extreme":
        risk = "High"
        notes.append("Extreme volatility — widen stops or stay out.")

    LATE_SESSIONS = {"NY Continuation", "NY Expansion", "London Development"}
    if sweep_stale and session_state in LATE_SESSIONS:
        if any(b in market_context for b in ("Sell Bias", "Buy Bias")):
            notes.append("Sweep is stale — setup already played out. No new entries.")
            risk = "Elevated"
            return {
                "summary":    summary.strip(),
                "risk_level": risk,
                "note":       " | ".join(notes),
                "no_trade":   True,
                "levels":     None,
                "trendline":  None,
            }

    levels = None
    # Suppress trade levels for Elevated risk — week 1 data: 0 wins from 10 Elevated signals.
    # Elevated risk means the system itself is uncertain — don't fire actionable levels.
    if risk == "Elevated":
        notes.append("Elevated risk — no trade levels generated. Wait for cleaner setup.")
        return {
            "summary":    summary.strip(),
            "risk_level": risk,
            "note":       " | ".join(notes),
            "no_trade":   True,
            "levels":     None,
            "trendline":  None,
        }

    if symbol and current_price and market_context not in ("Mean Reversion Risk", "Neutral — Await Confirmation"):
        levels = calculate_tp_sl(
            bias          = market_context,
            symbol        = symbol,
            current_price = current_price,
            asian_high    = asian_high,
            asian_low     = asian_low,
            prev_day_high = prev_day_high,
            prev_day_low  = prev_day_low,
            swept_level   = swept_level,
            adr_pips      = adr_pips or 0,
            adr_percent   = adr_percent,
            atr           = atr,
        )

    if levels and levels.get("suppressed"):
        notes.append(f"Setup RR too low ({levels.get('rr_tp1')}:1) — levels hidden. Wait for better entry.")
        risk   = "Low"
        levels = None

    # ── Previous day level signal injection ─────────────────────────────────────
    pd           = prev_day_signal or {}
    pd_available = pd.get("available", False)

    if pd_available:
        pd_dir    = pd["signal"]
        pd_entry  = pd["entry"]
        pd_sl     = pd["stop_loss"]
        pd_tp1    = pd["tp1"]
        pd_tp2    = pd["tp2"]
        pd_rr1    = pd["rr_tp1"]
        pd_rr2    = pd["rr_tp2"]
        pd_touch  = pd.get("touch_type", "")
        pd_mid    = pd.get("pd_mid", "")
        pd_ago    = pd.get("candles_ago", 0)
        arrow     = "▲" if pd_dir == "BUY" else "▼"

        pd_note = (
            f"{arrow} PDH/PDL signal: {pd_dir} | {pd_touch} | "
            f"Entry {pd_entry} SL {pd_sl} | "
            f"TP1 {pd_tp1} (R:R {pd_rr1}) | TP2 {pd_tp2} (R:R {pd_rr2}) | "
            f"{pd_ago}h ago"
        )
        notes.append(pd_note)

        # Only use prev_day as trade levels when no sweep signal exists.
        # NEVER mix levels from two different signal sources — direction and SL
        # must always come from the same source to avoid direction/SL mismatches.
        if levels is None and risk != "Elevated":
            levels = {
                "direction":     pd_dir,
                "entry_type":    pd.get("entry_type", "Limit — PDH/PDL retest"),
                "entry":         pd_entry,
                "sl":            pd_sl,
                "tp1":           pd_tp1,
                "tp2":           pd_tp2,
                "sl_pips":       pd.get("sl_pips"),
                "tp1_pips":      pd.get("tp1_pips"),
                "tp2_pips":      pd.get("tp2_pips"),
                "rr_tp1":        pd_rr1,
                "signal_source": "prev_day_level",
                "adr_warning":   None,
            }
            # Escalate risk if PDH/PDL direction agrees with sweep context
            bias_agrees = (
                (pd_dir == "BUY"  and "Buy"  in market_context) or
                (pd_dir == "SELL" and "Sell" in market_context)
            )
            if bias_agrees and risk == "Moderate":
                risk = "High"
                notes.append("PDH/PDL signal aligns with sweep bias — elevated conviction.")

        elif levels is not None:
            # Sweep signal already set levels — check if prev_day conflicts
            sweep_dir = levels.get("direction", "")
            if sweep_dir and sweep_dir != pd_dir:
                # Conflict: sweep says BUY, prev_day says SELL (or vice versa)
                # Remove the prev_day note to avoid confusing mixed signals
                # and warn instead
                notes = [n for n in notes if "PDH/PDL signal" not in n]
                notes.append(
                    f"⚠ PDH/PDL {pd_dir} conflicts with sweep {sweep_dir} — "
                    f"signals oppose, stay out until they align."
                )
                if risk not in ("High",):
                    risk = "Elevated"

    # ── Trendline signal injection ────────────────────────────────────────────
    tl           = trendline_signal or {}
    tl_available = tl.get("available", False)

    if tl_available:
        direction  = tl["signal"]
        rr         = tl.get("risk_reward")
        conf_pct   = int(round((tl.get("confidence") or 0) * 100))
        btype      = tl.get("break_type", "")
        touches    = tl.get("touches", 2)
        tl_session = (tl.get("session") or "").replace("_", " ").title()
        confirms   = tl.get("sweep_confirms", False)
        conflict   = tl.get("conflict", False)
        arrow      = "▲" if direction == "BUY" else "▼"

        if conflict:
            tl_note = (
                f"⚠ Trendline {direction} conflicts with sweep bias — "
                f"do not trade. Wait for signals to align."
            )
            notes.append(tl_note)
            if risk in ("High", "Elevated"):
                risk = "Elevated"

        elif confirms:
            btype_label = "Retest entry" if btype == "retest" else "Break entry"
            tl_note = (
                f"{arrow} Trendline {direction} confirms sweep — {btype_label} | "
                f"RR {rr}:1 | Confidence {conf_pct}% | "
                f"{touches} touches | {tl_session}"
            )
            notes.append(tl_note)
            if conf_pct >= 60 and risk == "Moderate":
                risk = "High"

        else:
            btype_label = "Retest entry" if btype == "retest" else "Break entry"
            tl_note = (
                f"{arrow} Trendline {direction} — {btype_label} | "
                f"RR {rr}:1 | Confidence {conf_pct}% | "
                f"No sweep confirmation | {tl_session}"
            )
            notes.append(tl_note)

    return {
        "summary":    summary.strip(),
        "risk_level": risk,
        "note":       " | ".join(notes) if notes else "",
        "no_trade":   levels is None and not tl_available and not pd_available,
        "levels":     levels,
        "trendline":  tl if tl_available else None,
    }