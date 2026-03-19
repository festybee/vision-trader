"""
ws_price_manager.py
───────────────────────────────────────────────────────────────
TwelveData WebSocket price manager.

Maintains a persistent WebSocket connection to TwelveData and
streams live price ticks into an in-memory store. Uses 0 REST
credits — WebSocket connections are counted against the WS
connection limit (8 on the Basic plan), not credit quota.

Usage pattern:
  - Subscribes to the first MAX_WS_SYMBOLS symbols on startup
  - Any symbol beyond MAX_WS_SYMBOLS falls back to REST /price
  - get_ws_price(symbol) returns the latest tick or None
  - Auto-reconnects with exponential backoff on disconnect

Started as a FastAPI lifespan background task in main.py.
"""

import asyncio
import json
import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────
MAX_WS_SYMBOLS   = 8          # TwelveData Basic plan WS limit
RECONNECT_DELAY  = 5          # seconds before first reconnect attempt
MAX_RECONNECT    = 60         # seconds cap on backoff
WS_TICK_STALE    = 120        # seconds — treat tick as stale if older than this
WS_URL_TEMPLATE  = "wss://ws.twelvedata.com/v1/quotes/price?apikey={apikey}"

# ── In-memory tick store ──────────────────────────────────────
# { "GBP/USD": {"price": 1.33456, "ts": 1741234567.89}, ... }
_ws_prices: dict = {}

# Symbols currently subscribed via WebSocket
_ws_symbols: list[str] = []

# Symbols confirmed active by TwelveData (subset of _ws_symbols)
# Failed symbols are automatically moved to REST fallback
_ws_confirmed: set[str] = set()
_ws_failed:    set[str] = set()


def get_ws_price(symbol: str) -> Optional[float]:
    """
    Return the latest WebSocket tick price for a symbol.
    Returns None if:
      - Symbol is not subscribed via WS
      - No tick received yet
      - Last tick is older than WS_TICK_STALE seconds
    """
    entry = _ws_prices.get(symbol)
    if not entry:
        return None
    if time.time() - entry["ts"] > WS_TICK_STALE:
        return None
    return entry["price"]


def get_ws_subscribed_symbols() -> list[str]:
    """
    Return symbols confirmed active by TwelveData.
    Failed symbols are excluded so refresh_live_prices() picks them up via REST.
    """
    # If no confirmations received yet, assume all subscribed (avoids REST hammering on startup)
    if not _ws_confirmed and not _ws_failed:
        return list(_ws_symbols)
    return list(_ws_confirmed)


def get_ws_failed_symbols() -> list[str]:
    """Return symbols that TwelveData rejected for WebSocket streaming."""
    return list(_ws_failed)


def init_ws_symbols(all_symbols: list[str]) -> tuple[list[str], list[str]]:
    """
    Split symbols into WS-covered and REST-fallback lists.
    First MAX_WS_SYMBOLS go to WebSocket, remainder fall back to REST.
    Returns (ws_symbols, rest_symbols).
    """
    ws  = all_symbols[:MAX_WS_SYMBOLS]
    rest = all_symbols[MAX_WS_SYMBOLS:]
    return ws, rest


async def _run_websocket(symbols: list[str], apikey: str) -> None:
    """
    Inner loop — connect, subscribe, and stream ticks.
    Raises on connection failure so the outer retry loop can handle it.
    """
    import websockets

    url = WS_URL_TEMPLATE.format(apikey=apikey)
    logger.info(f"WS connecting — subscribing to: {symbols}")

    async with websockets.connect(url, ping_interval=20, ping_timeout=10) as ws:
        # Subscribe to all symbols in one message
        await ws.send(json.dumps({
            "action": "subscribe",
            "params": {"symbols": ",".join(symbols)}
        }))
        logger.info("WS subscription sent")

        async for raw in ws:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            event = msg.get("event")

            if event == "price":
                symbol = msg.get("symbol")
                price  = msg.get("price")
                if symbol and price:
                    try:
                        _ws_prices[symbol] = {
                            "price": float(price),
                            "ts":    time.time()
                        }
                    except (ValueError, TypeError):
                        pass

            elif event == "subscribe-status":
                # TwelveData returns arrays: {"success": [...], "fails": [...]}
                for entry in msg.get("success", []):
                    sym = entry.get("symbol")
                    if sym:
                        _ws_confirmed.add(sym)
                        logger.info(f"WS confirmed: {sym} ({entry.get('exchange', '')})")
                for entry in msg.get("fails", []):
                    sym = entry.get("symbol")
                    if sym:
                        _ws_failed.add(sym)
                        _ws_confirmed.discard(sym)
                        logger.warning(
                            f"WS rejected: {sym} — not available on this plan, "
                            f"falling back to REST"
                        )

            elif event == "heartbeat":
                pass  # TwelveData sends periodic heartbeats — ignore

            elif event == "error":
                logger.error(f"WS error from server: {msg}")


async def run_ws_price_manager(symbols: list[str], apikey: str) -> None:
    """
    Persistent WebSocket manager with exponential backoff reconnect.
    Runs forever as a background task — call from FastAPI lifespan.
    """
    global _ws_symbols
    _ws_symbols = symbols[:MAX_WS_SYMBOLS]

    if not _ws_symbols:
        logger.info("WS manager: no symbols to subscribe — skipping")
        return

    if not apikey:
        logger.warning("WS manager: no API key — skipping")
        return

    delay = RECONNECT_DELAY

    while True:
        # Clear confirmation state on each (re)connect so we re-evaluate
        _ws_confirmed.clear()
        _ws_failed.clear()
        try:
            await _run_websocket(_ws_symbols, apikey)
            logger.warning("WS connection closed by server — reconnecting")
            delay = RECONNECT_DELAY

        except Exception as e:
            logger.warning(f"WS error: {e} — reconnecting in {delay}s")

        await asyncio.sleep(delay)
        delay = min(delay * 2, MAX_RECONNECT)  # exponential backoff, capped at 60s