from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.concurrency import run_in_threadpool
from app.services.market_state_engine import get_pair_state, get_pair_preview
from app.core.config import SYMBOLS, COMMODITY_SYMBOLS, COMMODITIES_ENABLED
from app.auth import get_current_user, require_paid_user
from app.models import User
import json

import logging
logger = logging.getLogger(__name__)

router = APIRouter()


def _commodity_disabled():
    return JSONResponse(
        status_code=503,
        content={
            "detail": "Commodity service is currently disabled.",
            "commodity_enabled": False
        }
    )


# ── Forex endpoints ───────────────────────────────────────────

@router.get("/market/preview")
def market_preview(current_user: User = Depends(get_current_user)):
    """Free tier — GBP/USD only, limited forex data."""
    return get_pair_preview(SYMBOLS[0])


@router.get("/market")
def market_overview(current_user: User = Depends(require_paid_user)):
    """Pro tier — all forex pairs, full data."""
    logger.info(f"Market overview requested — {len(SYMBOLS)} pairs")
    results = []
    for symbol in SYMBOLS:
        try:
            state = get_pair_state(symbol)
            results.append(state)
        except Exception as e:
            logger.error(f"Error fetching state for {symbol}: {e}", exc_info=True)
            results.append({"symbol": symbol, "error": True})
    return results


@router.get("/market/stream")
async def market_stream(current_user: User = Depends(require_paid_user)):
    """
    Pro tier — streaming endpoint.
    Sends each pair as a newline-delimited JSON object as soon as it is ready.
    The frontend renders each pair immediately rather than waiting for all 9.
    Uses Server-Sent Events format: each line is a complete JSON object.
    """
    async def generate():
        for symbol in SYMBOLS:
            try:
                state = await run_in_threadpool(get_pair_state, symbol)
                yield json.dumps(state) + "\n"
            except Exception as e:
                logger.error(f"Stream error for {symbol}: {e}", exc_info=True)
                yield json.dumps({"symbol": symbol, "error": True}) + "\n"

    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson"
    )


@router.get("/market/pair/{symbol:path}")
def market_pair_detail(symbol: str, current_user: User = Depends(require_paid_user)):
    """
    Pro tier — single pair state by symbol.
    Used by pair_detail.html so it fetches one pair instead of all of them.
    The :path converter handles the slash in symbols like GBP/USD.
    """
    if symbol not in SYMBOLS:
        raise HTTPException(status_code=404, detail=f"Symbol '{symbol}' not found.")
    try:
        return get_pair_state(symbol)
    except Exception as e:
        logger.error(f"Error fetching state for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch pair data.")


# ── Commodity endpoints ───────────────────────────────────────

@router.get("/market/commodities/preview")
def commodity_preview(current_user: User = Depends(get_current_user)):
    """Free tier — first commodity only, limited data."""
    if not COMMODITIES_ENABLED:
        return _commodity_disabled()
    from app.services.commodity_state_engine import get_commodity_preview
    return get_commodity_preview(COMMODITY_SYMBOLS[0])


@router.get("/market/commodities")
def commodity_overview(current_user: User = Depends(require_paid_user)):
    """Pro tier — all commodities, full M5 data."""
    if not COMMODITIES_ENABLED:
        return _commodity_disabled()
    from app.services.commodity_state_engine import get_commodity_state
    return [get_commodity_state(symbol) for symbol in COMMODITY_SYMBOLS]


# ── Feature flags endpoint ────────────────────────────────────

@router.get("/features")
def feature_flags(current_user: User = Depends(get_current_user)):
    """
    Returns which optional features are active.
    Dashboard calls this on load to decide which tabs to show.
    """
    return {
        "commodities_enabled": COMMODITIES_ENABLED
    }


# ── Cache debug endpoint ──────────────────────────────────────
# Protected by require_paid_user so it's not publicly accessible.
# Visit /market/debug/cache in your browser while logged in as a Pro user.

@router.get("/market/debug/cache")
def debug_cache(current_user: User = Depends(require_paid_user)):
    """
    Shows the current state of the in-memory candle cache.
    Useful for verifying cache hits, stored candle counts, and expiry times.
    Remove or restrict this endpoint before going to production.
    """
    import time
    from app.services.market_data import _cache, _price_cache

    now = time.time()

    candle_cache = {}
    for key, entry in _cache.items():
        expires_at  = entry.get("expires_at", 0)
        stored_size = entry.get("stored_size", len(entry.get("data", [])))
        candle_cache[key] = {
            "stored_candles": stored_size,
            "valid":          now < expires_at,
            "expires_in_secs": max(0, round(expires_at - now)),
            "sample_latest":  entry["data"][0] if entry.get("data") else None,
            "sample_oldest":  entry["data"][-1] if entry.get("data") else None,
        }

    price_cache = {}
    for symbol, entry in _price_cache.items():
        price_cache[symbol] = {
            "price":           entry.get("price"),
            "valid":           now < entry.get("expires_at", 0),
            "expires_in_secs": max(0, round(entry.get("expires_at", 0) - now)),
        }

    return {
        "candle_cache_entries": len(candle_cache),
        "price_cache_entries":  len(price_cache),
        "candle_cache":         candle_cache,
        "price_cache":          price_cache,
    }