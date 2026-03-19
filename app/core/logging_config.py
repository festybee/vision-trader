"""
logging_config.py
─────────────────────────────────────────────────────────────
Centralised logging setup for VisionTrader.

Outputs:
  - Console (stdout): human-readable, INFO+
  - logs/app.log: JSON structured, INFO+, rotating 10MB × 5 files
  - logs/error.log: JSON structured, ERROR+ only, rotating 5MB × 3 files

JSON log fields:
  timestamp, level, logger, message, [exc_info if exception]

Usage in any module:
  import logging
  logger = logging.getLogger(__name__)
  logger.info("something happened")
  logger.error("something broke", exc_info=True)
"""

import logging
import logging.handlers
import json
import os
import traceback
from datetime import datetime, timezone
from pathlib import Path


# ── Log directory ─────────────────────────────────────────────
LOG_DIR = Path(os.getenv("LOG_DIR", "logs"))
LOG_DIR.mkdir(exist_ok=True)


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON for easy parsing."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level":     record.levelname,
            "logger":    record.name,
            "message":   record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = traceback.format_exception(*record.exc_info)
        if record.stack_info:
            entry["stack"] = record.stack_info
        # Include any extra fields passed via logger.info("msg", extra={...})
        for key, val in record.__dict__.items():
            if key not in (
                "msg", "args", "levelname", "levelno", "pathname", "filename",
                "module", "exc_info", "exc_text", "stack_info", "lineno",
                "funcName", "created", "msecs", "relativeCreated", "thread",
                "threadName", "processName", "process", "message", "name",
                "taskName",
            ):
                entry[key] = val
        return json.dumps(entry)


class ConsoleFormatter(logging.Formatter):
    """Human-readable console output with colour level indicators."""
    COLOURS = {
        "DEBUG":    "\033[37m",   # white
        "INFO":     "\033[32m",   # green
        "WARNING":  "\033[33m",   # yellow
        "ERROR":    "\033[31m",   # red
        "CRITICAL": "\033[35m",   # magenta
    }
    RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        colour = self.COLOURS.get(record.levelname, "")
        ts     = datetime.now(timezone.utc).strftime("%H:%M:%S")
        name   = record.name.split(".")[-1]   # just the module name
        msg    = record.getMessage()
        line   = f"{colour}[{ts}] {record.levelname:<8}{self.RESET} {name}: {msg}"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def setup_logging(level: str = "INFO") -> None:
    """
    Call once at application startup (in main.py lifespan).
    Sets up all handlers and configures the root logger.
    """
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Remove any existing handlers (avoids duplicates on reload)
    root.handlers.clear()

    # ── Console handler ───────────────────────────────────────
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(ConsoleFormatter())
    root.addHandler(console)

    # ── Rotating app.log (all INFO+) ─────────────────────────
    app_file = logging.handlers.RotatingFileHandler(
        LOG_DIR / "app.log",
        maxBytes   = 10 * 1024 * 1024,   # 10 MB
        backupCount= 5,
        encoding   = "utf-8",
    )
    app_file.setLevel(logging.INFO)
    app_file.setFormatter(JsonFormatter())
    root.addHandler(app_file)

    # ── Rotating error.log (ERROR+ only) ─────────────────────
    err_file = logging.handlers.RotatingFileHandler(
        LOG_DIR / "error.log",
        maxBytes   = 5 * 1024 * 1024,    # 5 MB
        backupCount= 3,
        encoding   = "utf-8",
    )
    err_file.setLevel(logging.ERROR)
    err_file.setFormatter(JsonFormatter())
    root.addHandler(err_file)

    # Quieten noisy third-party loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("stripe").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

    logging.getLogger(__name__).info(
        f"Logging initialised — level={level}, log_dir={LOG_DIR.resolve()}"
    )