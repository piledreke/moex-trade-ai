"""JSON structured logging to stdout.

Secrets must never reach the logs. This module is the single place that defines
the output format and the redaction policy.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any, Iterable

from app.config import settings


_SECRET_KEY_PATTERNS = re.compile(
    r"(api[_-]?key|secret|token|password|session[_-]?string|hash|authorization)",
    re.IGNORECASE,
)

_RESERVED_LOG_KEYS = {
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "message",
    "asctime",
    "taskName",
}


def _redact(key: str, value: Any) -> Any:
    if isinstance(value, str) and _SECRET_KEY_PATTERNS.search(key or ""):
        if not value:
            return ""
        return f"***redacted:{len(value)}***"
    if isinstance(value, dict):
        return {k: _redact(k, v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(key, v) for v in value]
    return value


def _truncate(value: Any, limit: int = 2000) -> Any:
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + f"...<+{len(value) - limit}>"
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:  # noqa: D401
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)

        for key, value in record.__dict__.items():
            if key in _RESERVED_LOG_KEYS or key.startswith("_"):
                continue
            payload[key] = _truncate(_redact(key, value))

        try:
            return json.dumps(payload, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return json.dumps({"ts": payload["ts"], "level": payload["level"], "msg": str(payload.get("msg"))})


def setup_logging(level: str | None = None) -> None:
    """Configure root logger to emit JSON to stdout. Idempotent."""

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel((level or settings.log_level).upper())

    # Tame noisy third-party loggers a bit; still respect root level.
    for noisy in ("telethon", "asyncio", "httpx", "httpcore", "apscheduler"):
        logging.getLogger(noisy).setLevel(max(root.level, logging.INFO))


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields: Any) -> None:
    """Emit a structured event with extra fields."""

    extra: dict[str, Any] = {"event": event}
    for k, v in fields.items():
        if k in _RESERVED_LOG_KEYS:
            extra[f"x_{k}"] = v
        else:
            extra[k] = v
    logger.log(level, event, extra=extra)


def redact_iterable(values: Iterable[tuple[str, Any]]) -> dict[str, Any]:
    return {k: _redact(k, v) for k, v in values}
