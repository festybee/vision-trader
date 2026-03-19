"""
alert_routes.py — Telegram-only alert preferences
──────────────────────────────────────────────────
GET  /alerts/preferences   — load current prefs
POST /alerts/preferences   — save prefs
POST /alerts/test          — send a test Telegram message
"""

import logging
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import require_paid_user
from app.database import get_db
from app.models import User, AlertPreference
from app.services.alert_dispatcher import send_telegram, TELEGRAM_BOT_TOKEN

logger = logging.getLogger(__name__)
router = APIRouter()


class AlertPrefsIn(BaseModel):
    alert_sweep:        bool = True
    alert_breakout:     bool = True
    alert_session:      bool = True
    alert_trade_signal: bool = True
    pairs:              str  = "all"
    telegram_chat_id:   str  = ""


def _get_or_create_prefs(db: Session, user_id: int) -> AlertPreference:
    prefs = db.query(AlertPreference).filter_by(user_id=user_id).first()
    if not prefs:
        prefs = AlertPreference(user_id=user_id)
        db.add(prefs)
        db.commit()
        db.refresh(prefs)
    return prefs


def _prefs_to_dict(prefs: AlertPreference) -> dict:
    return {
        "alert_sweep":        prefs.alert_sweep,
        "alert_breakout":     prefs.alert_breakout,
        "alert_session":      prefs.alert_session,
        "alert_trade_signal": prefs.alert_trade_signal,
        "pairs":              prefs.pairs,
        "telegram_chat_id":   prefs.telegram_chat_id or "",
        "telegram_configured": bool(prefs.telegram_chat_id),
        "bot_configured":     bool(TELEGRAM_BOT_TOKEN),
    }


@router.get("/alerts/preferences")
def get_preferences(
    current_user: User = Depends(require_paid_user),
    db: Session        = Depends(get_db),
):
    return _prefs_to_dict(_get_or_create_prefs(db, current_user.id))


@router.post("/alerts/preferences")
def save_preferences(
    body: AlertPrefsIn,
    current_user: User = Depends(require_paid_user),
    db: Session        = Depends(get_db),
):
    prefs = _get_or_create_prefs(db, current_user.id)
    prefs.alert_sweep        = body.alert_sweep
    prefs.alert_breakout     = body.alert_breakout
    prefs.alert_session      = body.alert_session
    prefs.alert_trade_signal = body.alert_trade_signal
    prefs.pairs              = body.pairs.strip() or "all"
    prefs.telegram_chat_id   = body.telegram_chat_id.strip() or None
    db.commit()
    db.refresh(prefs)
    logger.info(f"Alert prefs saved for {current_user.email}")
    return {"ok": True, "preferences": _prefs_to_dict(prefs)}


@router.post("/alerts/test")
def send_test_alert(
    current_user: User = Depends(require_paid_user),
    db: Session        = Depends(get_db),
):
    prefs = _get_or_create_prefs(db, current_user.id)
    if not prefs.telegram_chat_id:
        return {"ok": False, "message": "No Telegram chat ID configured."}

    sent = send_telegram(
        prefs.telegram_chat_id,
        "<b>🔔 VisionTrader — Test Alert</b>\n\n"
        "✅ Your Telegram alerts are working correctly.\n"
        "📡 You will receive real alerts when signals fire.\n\n"
        "You can close this and return to the dashboard."
    )
    return {"ok": sent, "message": "Test sent." if sent else "Failed — check your chat ID."}