# app/models.py
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, ForeignKey
from sqlalchemy.orm import relationship
from app.database import Base
from datetime import datetime, timezone


class User(Base):
    __tablename__ = "users"

    id                        = Column(Integer, primary_key=True, index=True)
    email                     = Column(String, unique=True, index=True, nullable=False)
    password                  = Column(String, nullable=False)
    is_active                 = Column(Boolean, default=True)
    stripe_customer_id        = Column(String, nullable=True, index=True)
    stripe_subscription_active= Column(Boolean, default=False)


class AlertPreference(Base):
    """Per-user Telegram alert configuration — one row per user."""
    __tablename__ = "alert_preferences"

    id                  = Column(Integer, primary_key=True, index=True)
    user_id             = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)

    # ── Signal triggers ───────────────────────────────────────
    alert_sweep         = Column(Boolean, default=True)   # fresh Asian High/Low swept
    alert_breakout      = Column(Boolean, default=True)   # London breakout confirmed
    alert_session       = Column(Boolean, default=True)   # session window opens
    alert_trade_signal  = Column(Boolean, default=True)   # full signal with levels

    # ── Pair filter — "all" or comma-separated e.g. "GBP/USD,EUR/USD" ──
    pairs               = Column(String, default="all")

    # ── Telegram ──────────────────────────────────────────────
    telegram_chat_id    = Column(String, nullable=True)


class AlertLog(Base):
    """Deduplication — prevents the same alert firing more than once per 4h block."""
    __tablename__ = "alert_logs"

    id          = Column(Integer, primary_key=True, index=True)
    user_id     = Column(Integer, ForeignKey("users.id"), nullable=False)
    signal_key  = Column(String, nullable=False, index=True)
    # Format: "{symbol}_{signal_type}_{YYYY-MM-DD}_{4h_block}"
    sent_at     = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class TradeSignalLog(Base):
    """
    Logs every trade signal fired by the guidance engine.
    Outcomes are checked automatically on each 5-min market refresh
    using cached price data — no extra API calls.
    """
    __tablename__ = "trade_signal_logs"

    id           = Column(Integer, primary_key=True, index=True)
    symbol       = Column(String, nullable=False, index=True)
    direction    = Column(String, nullable=False)       # BUY / SELL
    signal_type  = Column(String, nullable=False)       # sweep / breakout
    session      = Column(String, nullable=True)
    risk_level   = Column(String, nullable=True)

    # ── Levels at time of signal ──────────────────────────────
    entry        = Column(String, nullable=True)        # stored as string to preserve dp
    stop_loss    = Column(String, nullable=True)
    tp1          = Column(String, nullable=True)
    tp2          = Column(String, nullable=True)
    sl_pips      = Column(String, nullable=True)
    tp1_rr       = Column(String, nullable=True)

    # ── Timestamps ────────────────────────────────────────────
    fired_at     = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    resolved_at  = Column(DateTime, nullable=True)

    # ── Outcome ───────────────────────────────────────────────
    # pending / tp1_hit / tp2_hit / sl_hit / expired
    outcome      = Column(String, default="pending", index=True)

    # Deduplication key — same format as AlertLog signal_key
    signal_key   = Column(String, nullable=False, unique=True, index=True)