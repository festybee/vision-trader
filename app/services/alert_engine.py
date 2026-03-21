"""
alert_engine.py
───────────────────────────────────────────────────────────────
Runs on the same 5-minute background task as market refresh.
Compares current market state against the deduplication log and
fires alerts for any new signals since last check.

Signal types:
  sweep      — fresh Asian High/Low swept
  breakout   — London breakout confirmed
  session    — session window just opened (London Expansion, NY Expansion)
  trade      — full trade signal with entry / SL / TP levels
  trendline  — trendline break detected (confirmed, trendline-only, or conflict)
"""

import logging
from datetime import datetime, timezone, timedelta

from sqlalchemy.orm import Session

from app.models import AlertPreference, AlertLog, User
from app.services.alert_dispatcher import dispatch_alert

logger = logging.getLogger(__name__)

def _fmt_price(price, symbol: str) -> str:
    if price is None:
        return "—"
    try:
        p = float(price)
        return f"{p:.3f}" if "JPY" in symbol else f"{p:.5f}"
    except (TypeError, ValueError):
        return str(price)

def _fmt_candles_ago(candles) -> str:
    try:
        n = int(candles)
        return "just now" if n == 0 else f"{n}h ago"
    except (TypeError, ValueError):
        return f"{candles}h ago"

ALERTABLE_SESSIONS = {"London Expansion", "NY Expansion", "London Development"}

COOLDOWN_HOURS = 4


# ── Deduplication ─────────────────────────────────────────────

def _signal_key(symbol: str, signal_type: str) -> str:
    now   = datetime.now(timezone.utc)
    block = now.hour // COOLDOWN_HOURS
    return f"{symbol}_{signal_type}_{now.strftime('%Y-%m-%d')}_{block}"


def _already_sent(db: Session, user_id: int, key: str) -> bool:
    return db.query(AlertLog).filter_by(user_id=user_id, signal_key=key).first() is not None


def _mark_sent(db: Session, user_id: int, key: str) -> None:
    db.add(AlertLog(user_id=user_id, signal_key=key))
    db.commit()


def _cleanup_old_logs(db: Session) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=48)
    db.query(AlertLog).filter(AlertLog.sent_at < cutoff).delete()
    db.commit()


# ── Pair filter ───────────────────────────────────────────────

def _user_wants_pair(prefs: AlertPreference, symbol: str) -> bool:
    if prefs.pairs == "all":
        return True
    return symbol in [p.strip() for p in prefs.pairs.split(",")]


# ── Signal builders ───────────────────────────────────────────

def _sweep_alert(symbol: str, state: dict) -> tuple[str, list[str]] | None:
    liq   = state.get("liquidity", {})
    event = liq.get("event", "")
    stale = liq.get("stale", True)

    if stale or "Swept" not in event:
        return None

    direction = "SELL" if "High" in event else "BUY"
    session   = state.get("session", {}).get("state", "")
    price     = state.get("price", {}).get("close")
    candles   = liq.get("candles_ago", "?")

    subject = f"{symbol} — {event}"
    body    = [
        f"📡 Signal: {event}",
        f"📈 Direction: {direction}",
        f"🕐 Session: {session}",
        f"💰 Price: {_fmt_price(price, symbol)}",
        f"⏱ Occurred: {_fmt_candles_ago(candles)}",
        "📊 Check dashboard for Entry / SL / TP levels.",
    ]
    return subject, body


def _breakout_alert(symbol: str, state: dict) -> tuple[str, list[str]] | None:
    bo    = state.get("breakout", {})
    event = bo.get("breakout", "")
    stale = bo.get("stale", True)

    if stale or "Breakout" not in event:
        return None

    direction = "BUY" if "Bullish" in event else "SELL"
    session   = state.get("session", {}).get("state", "")
    price     = state.get("price", {}).get("close")

    subject = f"{symbol} — {event}"
    body    = [
        f"Signal: {event}",
        f"Direction: {direction}",
        f"Session: {session}",
        f"Current Price: {price}",
        "Check dashboard for Entry / SL / TP levels.",
    ]
    return subject, body


def _session_alert(symbol: str, state: dict) -> tuple[str, list[str]] | None:
    session = state.get("session", {}).get("state", "")
    if session not in ALERTABLE_SESSIONS:
        return None

    subject = f"{symbol} — {session} now open"
    body    = [
        f"🕐 Session: {session}",
        f"💰 Price: {_fmt_price(state.get('price', {}).get('close'), symbol)}",
        "📊 Review dashboard for active setups.",
    ]
    return subject, body


def _trade_signal_alert(symbol: str, state: dict) -> tuple[str, list[str]] | None:
    guidance = state.get("guidance", {})
    levels   = guidance.get("levels")
    no_trade = guidance.get("no_trade", True)
    risk     = guidance.get("risk_level", "")

    if no_trade or not levels:
        return None

    # Elevated risk signals have 0% historical win rate — suppress alerts.
    # The dashboard still shows the setup context, but no Telegram alert fires.
    if risk == "Elevated":
        return None

    direction  = levels.get("direction", "")
    entry      = levels.get("entry")
    sl         = levels.get("sl")
    sl_pips    = levels.get("sl_pips")
    tp1        = levels.get("tp1")
    tp1_rr     = levels.get("rr_tp1")
    tp2        = levels.get("tp2")
    entry_type = levels.get("entry_type", "")
    adr_warn   = levels.get("adr_warning")
    bias       = guidance.get("summary", "")

    dir_emoji = "🟢" if direction == "BUY" else "🔴"
    subject = f"{symbol} — {dir_emoji} {direction} Trade Signal"
    body    = [
        f"📋 Bias: {bias[:60]}",
        f"{dir_emoji} Direction: {direction}",
        f"⚡ Entry: {entry_type}",
        f"🎯 Level: {entry}",
        f"🛑 Stop Loss: {sl} ({sl_pips}p)",
        f"✅ TP1: {tp1}  (R:R {tp1_rr})",
    ]
    if tp2 and tp2 != "—":
        body.append(f"🏆 TP2: {tp2}")
    if adr_warn:
        body.append(f"⚠️ {adr_warn}")

    return subject, body


def _prev_day_alert(symbol: str, state: dict) -> tuple[str, list[str]] | None:
    """
    Fires when a confirmed PDH or PDL retest signal is available.
    Only fires if the signal passed all fail conditions.
    """
    pd = state.get("prev_day", {})
    if not pd.get("available"):
        return None

    direction = pd.get("signal", "")
    touch     = pd.get("touch_type", "")
    entry     = pd.get("entry")
    sl        = pd.get("stop_loss")
    tp1       = pd.get("tp1")
    tp2       = pd.get("tp2")
    rr1       = pd.get("rr_tp1")
    rr2       = pd.get("rr_tp2")
    pdh       = pd.get("pdh")
    pdl       = pd.get("pdl")
    pd_mid    = pd.get("pd_mid")
    d_open    = pd.get("daily_open")
    ago       = pd.get("candles_ago", 0)
    price     = state.get("price", {}).get("close")
    session   = state.get("session", {}).get("state", "")

    dir_emoji = "🟢" if direction == "BUY" else "🔴"
    subject   = f"{symbol} — {dir_emoji} {direction} | PDH/PDL Retest Signal"

    body = [
        f"📐 Previous Day Level Retest — {touch}",
        f"",
        f"{dir_emoji} Direction: {direction}",
        f"🕐 Session: {session}  |  ⏱ {ago}h ago",
        f"💰 Current Price: {_fmt_price(price, symbol)}",
        f"",
        f"📊 Previous Day:  High {pdh}  |  Low {pdl}  |  Mid {pd_mid}",
        f"📅 Daily Open: {d_open}",
        f"",
        f"🎯 Entry:     {entry}",
        f"🛑 Stop Loss: {sl}",
        f"✅ TP1 (midpoint): {tp1}  R:R {rr1}:1",
        f"🏆 TP2 (opposite): {tp2}  R:R {rr2}:1",
    ]
    return subject, body


def _trendline_alert(symbol: str, state: dict) -> tuple[str, list[str]] | None:
    """
    Fires when a trendline break is detected on the current bar.

    Three distinct alert formats based on confluence state:
      - sweep_confirms=True  → both signals agree, highest conviction
      - conflict=True        → signals oppose, warn the trader off
      - neither              → trendline only, lower conviction note

    Conflict alerts still fire so traders know NOT to enter — suppressing
    them would leave a trader with a sweep signal and no warning that
    the trendline opposes it.
    """
    tl = state.get("trendline", {})

    if not tl.get("available"):
        return None

    signal    = tl.get("signal", "")           # "BUY" or "SELL"
    confirms  = tl.get("sweep_confirms", False)
    conflict  = tl.get("conflict", False)
    btype     = tl.get("break_type", "")       # "immediate" or "retest"
    tl_dir    = tl.get("tl_direction", "")     # "up" or "down"
    entry     = tl.get("entry")
    sl        = tl.get("stop_loss")
    tp        = tl.get("take_profit")
    rr        = tl.get("risk_reward")
    conf_pct  = int(round((tl.get("confidence") or 0) * 100))
    touches   = tl.get("touches", 2)
    session   = (tl.get("session") or "").replace("_", " ").title()
    price     = state.get("price", {}).get("close")
    reasons   = tl.get("reasons", [])

    dir_emoji  = "🟢" if signal == "BUY" else "🔴"
    btype_label = "Retest entry ✓" if btype == "retest" else "Break entry ⚡"
    tl_broke    = "Uptrend line ↓" if tl_dir == "up" else "Downtrend line ↑"

    # ── Conflict — both signals oppose each other ─────────────────────────
    if conflict:
        subject = f"{symbol} — ⚠️ Signal Conflict | {signal} trendline vs sweep"
        body = [
            f"⚠️ Trendline and sweep signals CONFLICT — stay out.",
            f"",
            f"📐 Trendline says: {dir_emoji} {signal}",
            f"💧 Sweep says: {'SELL' if signal == 'BUY' else 'BUY'}",
            f"🕐 Session: {session}",
            f"💰 Price: {_fmt_price(price, symbol)}",
            f"",
            f"Do not enter. Wait for signals to align.",
        ]
        return subject, body

    # ── Sweep confirmed — both agree ──────────────────────────────────────
    if confirms:
        subject = f"{symbol} — {dir_emoji} {signal} | Trendline + Sweep Confirmed"
        body = [
            f"📐 Trendline break + liquidity sweep both confirm {signal}.",
            f"",
            f"{dir_emoji} Direction: {signal}",
            f"📊 Break type: {btype_label}",
            f"〰️ Broke: {tl_broke}",
            f"🕐 Session: {session}",
            f"💰 Current Price: {_fmt_price(price, symbol)}",
            f"",
            f"🎯 Entry: {_fmt_price(entry, symbol)}",
            f"🛑 Stop Loss: {_fmt_price(sl, symbol)}",
            f"✅ Take Profit: {_fmt_price(tp, symbol)}",
            f"📈 R:R — 1:{rr}",
            f"",
            f"🔢 Confidence: {conf_pct}%  |  TL touches: {touches}",
        ]
        return subject, body

    # ── Trendline only — no sweep confirmation ────────────────────────────
    subject = f"{symbol} — 📐 {signal} Trendline Break | No Sweep"
    body = [
        f"Trendline break detected — no liquidity sweep to confirm.",
        f"",
        f"{dir_emoji} Direction: {signal}",
        f"📊 Break type: {btype_label}",
        f"〰️ Broke: {tl_broke}",
        f"🕐 Session: {session}",
        f"💰 Current Price: {_fmt_price(price, symbol)}",
        f"",
        f"🎯 Entry: {_fmt_price(entry, symbol)}",
        f"🛑 Stop Loss: {_fmt_price(sl, symbol)}",
        f"✅ Take Profit: {_fmt_price(tp, symbol)}",
        f"📈 R:R — 1:{rr}",
        f"",
        f"🔢 Confidence: {conf_pct}%  |  TL touches: {touches}",
        f"⚠️ Lower conviction — no sweep confirmation.",
    ]
    return subject, body


# ── Main runner ───────────────────────────────────────────────

def process_alerts(db: Session, symbol: str, state: dict) -> None:
    """
    Called once per symbol after market state is refreshed.
    Checks all Pro users' alert preferences and dispatches as needed.
    """
    try:
        users_with_prefs = (
            db.query(User, AlertPreference)
            .join(AlertPreference, AlertPreference.user_id == User.id)
            .filter(User.stripe_subscription_active == True)
            .all()
        )

        if not users_with_prefs:
            return

        _cleanup_old_logs(db)

        for user, prefs in users_with_prefs:
            if not _user_wants_pair(prefs, symbol):
                continue

            candidates: list[tuple[str, str, list[str]]] = []

            if prefs.alert_sweep:
                r = _sweep_alert(symbol, state)
                if r:
                    candidates.append(("sweep", r[0], r[1]))

            if prefs.alert_breakout:
                r = _breakout_alert(symbol, state)
                if r:
                    candidates.append(("breakout", r[0], r[1]))

            if prefs.alert_session:
                r = _session_alert(symbol, state)
                if r:
                    candidates.append(("session", r[0], r[1]))

            if prefs.alert_trade_signal:
                r = _trade_signal_alert(symbol, state)
                if r:
                    candidates.append(("trade", r[0], r[1]))

            # Trendline alert fires whenever alert_trade_signal is enabled —
            # it is a trade signal, just sourced from trendline detection rather
            # than the liquidity sweep engine. No separate DB column needed.
            if prefs.alert_trade_signal:
                r = _trendline_alert(symbol, state)
                if r:
                    tl      = state.get("trendline", {})
                    tl_type = "trendline_conflict" if tl.get("conflict") else "trendline"
                    candidates.append((tl_type, r[0], r[1]))

            if prefs.alert_trade_signal:
                r = _prev_day_alert(symbol, state)
                if r:
                    candidates.append(("prev_day_level", r[0], r[1]))

            for signal_type, subject, body in candidates:
                key = _signal_key(symbol, signal_type)
                if _already_sent(db, user.id, key):
                    continue
                dispatch_alert(subject, body, prefs, symbol=symbol)
                _mark_sent(db, user.id, key)
                logger.info(f"Alert fired: user={user.email} symbol={symbol} type={signal_type}")

    except Exception as e:
        logger.error(f"Alert processing error for {symbol}: {e}", exc_info=True)