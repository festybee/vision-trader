"""
alert_dispatcher.py
───────────────────────────────────────────────────────────────
Telegram-only alert delivery for VisionTrader.

Setup:
  1. Create a bot via @BotFather → get TELEGRAM_BOT_TOKEN
  2. User starts a chat with the bot and sends /start
  3. User pastes their chat_id into the Alerts panel
"""

import logging
import os
from urllib.parse import quote

import requests

logger = logging.getLogger(__name__)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
DOMAIN             = os.getenv("DOMAIN", "http://localhost:8000")


def send_telegram(chat_id: str, message: str) -> bool:
    if not TELEGRAM_BOT_TOKEN:
        logger.warning("Telegram not configured — set TELEGRAM_BOT_TOKEN in .env")
        return False
    try:
        url  = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        resp = requests.post(url, json={
            "chat_id":    chat_id,
            "text":       message,
            "parse_mode": "HTML",
        }, timeout=8)
        if resp.status_code == 200:
            logger.info(f"Telegram alert sent to {chat_id}")
            return True
        logger.warning(f"Telegram send failed: {resp.status_code} — {resp.text}")
        return False
    except Exception as e:
        logger.error(f"Telegram error: {e}", exc_info=True)
        return False


def dispatch_alert(subject: str, body_lines: list[str], prefs, symbol: str = "") -> None:
    """
    Fire a Telegram alert if the user has a chat_id configured.
    Links directly to the pair detail page when symbol is provided.
    """
    if not prefs.telegram_chat_id:
        return

    lines = "\n".join(f"{line}" for line in body_lines)

    # Link to pair detail page when symbol known, else dashboard
    if symbol:
        pair_url  = f"{DOMAIN}/pair/{quote(symbol, safe='')}"
        link_line = f'''<a href="{pair_url}">📊 View {symbol} Setup →</a>  <a href="{DOMAIN}/dashboard">Dashboard →</a>'''
    else:
        link_line = f'''<a href="{DOMAIN}/dashboard">📊 Open Dashboard →</a>'''

    message = (
        f"<b>🔔 VisionTrader</b>\n"
        f"<b>{subject}</b>\n\n"
        f"{lines}\n\n"
        f"{link_line}"
    )
    send_telegram(prefs.telegram_chat_id, message)