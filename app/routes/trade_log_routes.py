"""
trade_log_routes.py
───────────────────────────────────────────────────────────────
GET /trade-log          — paginated signal history (Pro only)
GET /trade-log/stats    — win rate summary per pair
"""

import logging
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.auth import require_paid_user
from app.database import get_db
from app.models import User, TradeSignalLog

logger = logging.getLogger(__name__)
router = APIRouter()

OUTCOME_LABELS = {
    "pending":  "⏳ Pending",
    "tp1_hit":  "✅ TP1 Hit",
    "tp2_hit":  "🎯 TP2 Hit",
    "sl_hit":   "❌ SL Hit",
    "expired":  "⌛ Expired",
}


def _row_to_dict(row: TradeSignalLog) -> dict:
    return {
        "id":           row.id,
        "symbol":       row.symbol,
        "direction":    row.direction,
        "signal_type":  row.signal_type,
        "session":      row.session,
        "risk_level":   row.risk_level,
        "entry":        row.entry,
        "stop_loss":    row.stop_loss,
        "tp1":          row.tp1,
        "tp2":          row.tp2,
        "sl_pips":      row.sl_pips,
        "tp1_rr":       row.tp1_rr,
        "fired_at":     row.fired_at.strftime("%Y-%m-%d %H:%M") if row.fired_at else None,
        "resolved_at":  row.resolved_at.strftime("%Y-%m-%d %H:%M") if row.resolved_at else None,
        "outcome":      row.outcome,
        "outcome_label":OUTCOME_LABELS.get(row.outcome, row.outcome),
    }


@router.get("/trade-log")
def get_trade_log(
    symbol:   str  = Query(None),
    outcome:  str  = Query(None),
    page:     int  = Query(1, ge=1),
    per_page: int  = Query(20, ge=1, le=100),
    current_user: User    = Depends(require_paid_user),
    db:       Session     = Depends(get_db),
):
    q = db.query(TradeSignalLog).order_by(TradeSignalLog.fired_at.desc())

    if symbol:
        q = q.filter(TradeSignalLog.symbol == symbol)
    if outcome:
        q = q.filter(TradeSignalLog.outcome == outcome)

    total  = q.count()
    rows   = q.offset((page - 1) * per_page).limit(per_page).all()

    return {
        "total":    total,
        "page":     page,
        "per_page": per_page,
        "results":  [_row_to_dict(r) for r in rows],
    }


@router.get("/trade-log/stats")
def get_trade_log_stats(
    current_user: User    = Depends(require_paid_user),
    db:       Session     = Depends(get_db),
):
    """
    Per-symbol win rate summary.
    Only counts resolved signals (tp1_hit, tp2_hit, sl_hit) — not pending/expired.
    """
    rows = db.query(TradeSignalLog).filter(
        TradeSignalLog.outcome.in_(["tp1_hit", "tp2_hit", "sl_hit"])
    ).all()

    stats: dict[str, dict] = {}
    for row in rows:
        s = stats.setdefault(row.symbol, {
            "symbol": row.symbol, "total": 0,
            "tp1_hit": 0, "tp2_hit": 0, "sl_hit": 0,
            "win_rate": 0.0,
        })
        s["total"]       += 1
        s[row.outcome]   += 1

    for s in stats.values():
        wins         = s["tp1_hit"] + s["tp2_hit"]
        s["win_rate"] = round(wins / s["total"] * 100, 1) if s["total"] else 0.0

    # Overall
    all_total = sum(s["total"] for s in stats.values())
    all_wins  = sum(s["tp1_hit"] + s["tp2_hit"] for s in stats.values())

    return {
        "by_symbol": sorted(stats.values(), key=lambda x: x["total"], reverse=True),
        "overall": {
            "total":    all_total,
            "wins":     all_wins,
            "losses":   sum(s["sl_hit"] for s in stats.values()),
            "win_rate": round(all_wins / all_total * 100, 1) if all_total else 0.0,
        }
    }