from fastapi import APIRouter, Depends, Query
from app.auth import get_current_user, require_paid_user   # ← fixed in bug #1
from app.models import User
from app import session_logic
from app.session_logic import get_full_session_table, get_current_utc, get_market_state
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import HTTPException


router = APIRouter(prefix="/sessions", tags=["Sessions"])


@router.get("/")
def get_sessions(current_user: User = Depends(get_current_user)):
    return {"message": f"Hello {current_user.email}, here are your free sessions"}


@router.get("/premium")
def get_premium_sessions(current_user: User = Depends(require_paid_user)):
    return {"sessions": ["premium_session1", "premium_session2"]}


@router.get("/active")
def active_sessions(current_user: User = Depends(get_current_user)):  # ← auth added
    return {
        "active_sessions": session_logic.get_active_sessions()
    }


@router.get("/table")
def session_table(
    timezone: str = Query("UTC"),
    current_user: User = Depends(get_current_user)            # ← auth added
):
    try:
        return get_full_session_table(timezone)
    except ZoneInfoNotFoundError:
        raise HTTPException(status_code=400, detail=f"Invalid timezone: {timezone}")


@router.get("/market-state")
def market_state(
    timezone: str = Query(...),
    current_user: User = Depends(get_current_user)            # ← auth added
):
    try:
        now_utc = get_current_utc()
        london_tz = ZoneInfo("Europe/London")
        now_london = now_utc.astimezone(london_tz)
        return get_market_state(now_london)
    except ZoneInfoNotFoundError:
        raise HTTPException(status_code=400, detail=f"Invalid timezone: {timezone}")