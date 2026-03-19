"""
telegram_bot.py
───────────────────────────────────────────────────────────────
Minimal Telegram bot polling loop.
Runs as a background asyncio task inside the FastAPI lifespan.

Uses asyncio.to_thread so the blocking requests call never
freezes the event loop.
"""

import asyncio
import logging
import os

import requests

logger = logging.getLogger(__name__)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
POLL_TIMEOUT       = 30   # seconds Telegram holds the connection
REQUESTS_TIMEOUT   = 40   # must exceed POLL_TIMEOUT


def _api(method: str, **kwargs) -> dict:
    url  = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
    resp = requests.post(url, json=kwargs, timeout=REQUESTS_TIMEOUT)
    resp.raise_for_status()
    return resp.json()


def _send(chat_id: int, text: str) -> None:
    try:
        _api("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML")
    except Exception as e:
        logger.error(f"Telegram sendMessage failed: {e}")


def _handle_update(update: dict) -> None:
    message = update.get("message", {})
    text    = message.get("text", "").strip()
    chat    = message.get("chat", {})
    chat_id = chat.get("id")
    name    = chat.get("first_name", "there")

    if not chat_id:
        return

    if text.startswith("/start"):
        _send(
            chat_id,
            f"👋 Hi <b>{name}</b>, welcome to VisionTrader alerts!\n\n"
            f"Your Telegram chat ID is:\n\n"
            f"<code>{chat_id}</code>\n\n"
            f"Copy that number and paste it into the "
            f"<b>🔔 Alerts</b> panel on your dashboard to activate alerts."
        )
        logger.info(f"Telegram /start — chat_id={chat_id} name={name}")
    else:
        _send(chat_id, "Send /start to get your chat ID for VisionTrader alerts.")


def _poll_once(offset: int) -> tuple[list, int]:
    """Blocking — runs in a thread via asyncio.to_thread."""
    result  = _api("getUpdates", offset=offset, timeout=POLL_TIMEOUT, allowed_updates=["message"])
    updates = result.get("result", [])
    new_offset = offset
    for update in updates:
        _handle_update(update)
        new_offset = update["update_id"] + 1
    return updates, new_offset


def _clear_webhook() -> None:
    """
    Drop any existing webhook and pending updates.
    Telegram only allows one active polling session per bot token.
    Calling this on startup evicts any stale session from a previous run.
    """
    try:
        _api("deleteWebhook", drop_pending_updates=True)
    except Exception as e:
        logger.warning(f"Telegram deleteWebhook failed (non-fatal): {e}")


async def run_bot_polling() -> None:
    """Non-blocking polling loop — runs as a background asyncio task."""
    if not TELEGRAM_BOT_TOKEN:
        logger.warning("TELEGRAM_BOT_TOKEN not set — bot polling disabled")
        return

    # Evict any stale polling session from a previous (unclean) restart
    await asyncio.to_thread(_clear_webhook)
    logger.info("Telegram bot polling started")

    offset      = 0
    retry_delay = 5   # seconds — doubles on repeated errors, capped at 60s

    while True:
        try:
            _, offset = await asyncio.to_thread(_poll_once, offset)
            retry_delay = 5  # reset backoff on success

        except asyncio.CancelledError:
            logger.info("Telegram bot polling stopped")
            return

        except requests.exceptions.ReadTimeout:
            pass  # normal — no messages during the 30s long-poll window

        except requests.exceptions.HTTPError as e:
            status = getattr(e.response, "status_code", None)
            if status == 409:
                # Another instance is still polling — wait longer for it to die
                logger.warning(f"Telegram 409 Conflict — another session active, retrying in {retry_delay}s")
            else:
                logger.error(f"Telegram HTTP error: {e}")
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 60)  # exponential backoff, cap 60s

        except Exception as e:
            logger.error(f"Telegram polling error: {e}", exc_info=True)
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 60)