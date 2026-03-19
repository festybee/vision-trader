"""
trendline_service/router.py
----------------------------
Drop-in FastAPI router for VisionTrader.

Mount in your main app:

    from trendline_service.router import router as trendline_router
    app.include_router(trendline_router, prefix="/api/v1/trendlines", tags=["trendlines"])

Endpoints:
    GET  /api/v1/trendlines/signals/{symbol}   — full historical signal scan
    GET  /api/v1/trendlines/live/{symbol}      — latest bar only (for scheduler/webhook)
    GET  /api/v1/trendlines/lines/{symbol}     — raw trendline objects (for charting)
    GET  /api/v1/trendlines/swings/{symbol}    — raw swing points (for charting)
"""

from __future__ import annotations
import httpx
from fastapi import APIRouter, HTTPException, Query, Depends
from typing import Optional

from . import TrendlineService, TwelveDataAdapter

router = APIRouter()


# ------------------------------------------------------------------
# Shared service instance (customise defaults here)
# ------------------------------------------------------------------

def get_service() -> TrendlineService:
    return TrendlineService(
        swing_lookback=3,
        min_touches=2,
        break_buffer=0.0002,
        retest_window=10,
        atr_sl_multiplier=1.5,
        atr_tp_multiplier=3.0,
        allowed_sessions=["london", "new_york"],
        require_trend_align=True,
        min_rr=1.5,
    )


# ------------------------------------------------------------------
# TwelveData fetch helper
# Pull this from your existing TwelveData cache/client in VisionTrader
# ------------------------------------------------------------------

async def fetch_td(
    symbol:    str,
    interval:  str,
    outputsize: int,
    api_key:   str,
) -> dict:
    url = "https://api.twelvedata.com/time_series"
    params = {
        "symbol":     symbol,
        "interval":   interval,
        "outputsize": outputsize,
        "apikey":     api_key,
    }
    async with httpx.AsyncClient() as client:
        r = await client.get(url, params=params, timeout=15)
        r.raise_for_status()
        data = r.json()
        if data.get("status") == "error":
            raise HTTPException(status_code=400, detail=data.get("message", "TwelveData error"))
        return data


# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------

@router.get("/signals/{symbol}")
async def get_signals(
    symbol:     str,
    interval:   str   = Query("1h",   description="TwelveData interval e.g. 1h, 15min"),
    outputsize: int   = Query(200,    description="Number of candles to fetch"),
    api_key:    str   = Query(...,    description="TwelveData API key"),
    svc: TrendlineService = Depends(get_service),
):
    """
    Run full trendline break signal scan for a symbol.
    Returns all signals found in the candle window.
    """
    api_data    = await fetch_td(symbol, interval, outputsize, api_key)
    h4_api_data = await fetch_td(symbol, "4h",    100,        api_key)

    signals = svc.process_from_api(
        symbol=symbol,
        timeframe=interval,
        api_data=api_data,
        h4_api_data=h4_api_data,
        live_only=False,
    )

    return {
        "symbol":   symbol,
        "interval": interval,
        "count":    len(signals),
        "signals":  [s.to_dict() for s in signals],
    }


@router.get("/live/{symbol}")
async def get_live_signal(
    symbol:     str,
    interval:   str = Query("1h"),
    outputsize: int = Query(150),
    api_key:    str = Query(...),
    svc: TrendlineService = Depends(get_service),
):
    """
    Check only the most recent bar for a trendline break signal.
    Call this from your scheduler on each new bar close.
    """
    api_data    = await fetch_td(symbol, interval, outputsize, api_key)
    h4_api_data = await fetch_td(symbol, "4h",    100,        api_key)

    signals = svc.process_from_api(
        symbol=symbol,
        timeframe=interval,
        api_data=api_data,
        h4_api_data=h4_api_data,
        live_only=True,
    )

    return {
        "symbol":      symbol,
        "interval":    interval,
        "signal_found": len(signals) > 0,
        "signals":     [s.to_dict() for s in signals],
    }


@router.get("/lines/{symbol}")
async def get_trendlines(
    symbol:     str,
    interval:   str = Query("1h"),
    outputsize: int = Query(150),
    api_key:    str = Query(...),
    svc: TrendlineService = Depends(get_service),
):
    """
    Return current active trendlines for charting overlay.
    """
    api_data = await fetch_td(symbol, interval, outputsize, api_key)
    candles  = TwelveDataAdapter.from_api_response(api_data)

    swing_highs, swing_lows = svc.get_swings(candles)
    up_lines, down_lines    = svc.get_trendlines(swing_highs, swing_lows)

    return {
        "symbol":        symbol,
        "interval":      interval,
        "uptrend_lines": [tl.to_dict() for tl in up_lines],
        "down_lines":    [tl.to_dict() for tl in down_lines],
    }


@router.get("/swings/{symbol}")
async def get_swings(
    symbol:     str,
    interval:   str = Query("1h"),
    outputsize: int = Query(150),
    api_key:    str = Query(...),
    svc: TrendlineService = Depends(get_service),
):
    """
    Return detected swing highs and lows for charting.
    """
    api_data = await fetch_td(symbol, interval, outputsize, api_key)
    candles  = TwelveDataAdapter.from_api_response(api_data)

    swing_highs, swing_lows = svc.get_swings(candles)

    return {
        "symbol":       symbol,
        "interval":     interval,
        "swing_highs":  [s.to_dict() for s in swing_highs],
        "swing_lows":   [s.to_dict() for s in swing_lows],
    }
