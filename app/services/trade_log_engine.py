"""
trade_log_engine.py
───────────────────────────────────────────────────────────────
Two responsibilities:

1. log_trade_signal(db, symbol, state)
   Called on every market refresh. If a fresh trade signal with
   levels exists and hasn't been logged yet, writes a new row.

2. check_pending_outcomes(db, symbol, current_price)
   Called on every market refresh using the price already in
   memory — zero extra API calls. Walks pending signals for
   this symbol and marks tp1_hit / tp2_hit / sl_hit / expired.

Signals expire after 24 hours if no outcome is hit.
"""

import logging
from datetime import datetime, timezone, timedelta

from sqlalchemy.orm import Session

from app.models import TradeSignalLog

logger = logging.getLogger(__name__)

SIGNAL_EXPIRY_HOURS = 24   # mark as expired if still pending after this


# ── Dedup key — reuse same format as alert_engine ─────────────

def _signal_key(symbol: str, direction: str, signal_type: str) -> str:
    """One log entry per symbol+direction+type per 4-hour block."""
    now   = datetime.now(timezone.utc)
    block = now.hour // 4
    return f"tlog_{symbol}_{direction}_{signal_type}_{now.strftime('%Y-%m-%d')}_{block}"


# ── Log new signal ────────────────────────────────────────────

def _log_prev_day_signal(db: Session, symbol: str, state: dict, pd: dict) -> None:
    """Log a standalone previous day level signal."""
    try:
        direction = pd.get("signal", "")
        if not direction:
            return
        key = _signal_key(symbol, direction, "prev_day_level")
        if db.query(TradeSignalLog).filter_by(signal_key=key).first():
            return
        row = TradeSignalLog(
            symbol      = symbol,
            direction   = direction,
            signal_type = "prev_day_level",
            session     = state.get("session", {}).get("state"),
            risk_level  = state.get("guidance", {}).get("risk_level"),
            entry       = pd.get("entry", ""),
            stop_loss   = pd.get("stop_loss", ""),
            tp1         = pd.get("tp1", ""),
            tp2         = pd.get("tp2", ""),
            sl_pips     = str(pd.get("sl_pips", "")),
            tp1_rr      = str(pd.get("rr_tp1", "")),
            signal_key  = key,
            outcome     = "pending",
        )
        db.add(row)
        db.commit()
        logger.info(f"PDH/PDL signal logged: {symbol} {direction}")
    except Exception as e:
        logger.error(f"_log_prev_day_signal error {symbol}: {e}", exc_info=True)


def log_trade_signal(db: Session, symbol: str, state: dict) -> None:
    """Write a new trade signal row if one doesn't exist for this block."""
    try:
        guidance = state.get("guidance", {})
        levels   = guidance.get("levels")
        no_trade = guidance.get("no_trade", True)

        # Also check for standalone prev_day signal
        pd = state.get("prev_day", {})
        if pd.get("available") and (no_trade or not levels):
            _log_prev_day_signal(db, symbol, state, pd)
            return

        if no_trade or not levels:
            return

        direction   = levels.get("direction", "")
        entry_type  = levels.get("entry_type", "")
        # Detect signal source
        sig_src     = levels.get("signal_source", "")
        if sig_src == "prev_day_level":
            signal_type = "prev_day_level"
        elif "swept" in entry_type.lower() or "limit" in entry_type.lower():
            signal_type = "sweep"
        else:
            signal_type = "breakout"

        if not direction:
            return

        key = _signal_key(symbol, direction, signal_type)

        # Skip if already logged this block
        if db.query(TradeSignalLog).filter_by(signal_key=key).first():
            return

        row = TradeSignalLog(
            symbol      = symbol,
            direction   = direction,
            signal_type = signal_type,
            session     = state.get("session", {}).get("state"),
            risk_level  = guidance.get("risk_level"),
            entry       = str(levels.get("entry", "")),
            stop_loss   = str(levels.get("sl", "")),
            tp1         = str(levels.get("tp1", "")),
            tp2         = str(levels.get("tp2", "")),
            sl_pips     = str(levels.get("sl_pips", "")),
            tp1_rr      = str(levels.get("rr_tp1", "")),
            signal_key  = key,
            outcome     = "pending",
        )
        db.add(row)
        db.commit()
        logger.info(f"Trade signal logged: {symbol} {direction} {signal_type}")

    except Exception as e:
        logger.error(f"trade_log log_signal error {symbol}: {e}", exc_info=True)


# ── Check pending outcomes ────────────────────────────────────

def _to_float(val) -> float | None:
    try:
        return float(val) if val else None
    except (ValueError, TypeError):
        return None


def check_pending_outcomes(db: Session, symbol: str, current_price: float) -> None:
    """
    Compare current price against pending signal levels.
    Uses price already fetched — no extra API calls.
    """
    try:
        now     = datetime.now(timezone.utc)
        cutoff  = now - timedelta(hours=SIGNAL_EXPIRY_HOURS)

        pending = (
            db.query(TradeSignalLog)
            .filter_by(symbol=symbol, outcome="pending")
            .filter(TradeSignalLog.fired_at >= cutoff)
            .all()
        )

        for row in pending:
            entry = _to_float(row.entry)
            sl    = _to_float(row.stop_loss)
            tp1   = _to_float(row.tp1)
            tp2   = _to_float(row.tp2) if row.tp2 else None

            if not entry or not sl or not tp1:
                continue

            outcome = None

            if row.direction == "SELL":
                if current_price >= sl:
                    outcome = "sl_hit"
                elif tp2 and current_price <= tp2:
                    outcome = "tp2_hit"
                elif current_price <= tp1:
                    outcome = "tp1_hit"
            elif row.direction == "BUY":
                if current_price <= sl:
                    outcome = "sl_hit"
                elif tp2 and current_price >= tp2:
                    outcome = "tp2_hit"
                elif current_price >= tp1:
                    outcome = "tp1_hit"

            if outcome:
                row.outcome     = outcome
                row.resolved_at = now
                db.commit()
                logger.info(f"Trade outcome: {symbol} {row.direction} → {outcome} at {current_price}")

        # Expire stale pending signals
        expired = (
            db.query(TradeSignalLog)
            .filter_by(symbol=symbol, outcome="pending")
            .filter(TradeSignalLog.fired_at < cutoff)
            .all()
        )
        for row in expired:
            row.outcome     = "expired"
            row.resolved_at = now
        if expired:
            db.commit()
            logger.info(f"Expired {len(expired)} stale signals for {symbol}")

    except Exception as e:
        logger.error(f"trade_log outcome check error {symbol}: {e}", exc_info=True)