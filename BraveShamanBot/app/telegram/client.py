"""Telethon client factory + channel resolution.

Telethon is an optional dependency at import time so the rest of the service
(``serve``, ``doctor``, tests) keeps working even without it installed.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Iterable

from app.config import settings

logger = logging.getLogger(__name__)


def build_client(session_dir: Path | None = None):  # -> TelegramClient
    """Create a Telethon ``TelegramClient`` using env credentials.

    Prefers ``TELEGRAM_SESSION_STRING`` if provided, otherwise falls back to a
    persistent file session named ``TELEGRAM_SESSION_NAME`` stored under
    ``session_dir`` (defaults to the parent of ``DB_PATH``).
    """

    try:
        from telethon import TelegramClient  # type: ignore
        from telethon.sessions import StringSession  # type: ignore
    except ImportError as exc:  # pragma: no cover - import-time only
        raise RuntimeError(
            "Telethon is not installed; install requirements.txt to enable Telegram"
        ) from exc

    if not settings.telegram_api_id or not settings.telegram_api_hash:
        raise RuntimeError(
            "TELEGRAM_API_ID / TELEGRAM_API_HASH must be set to enable the Telegram listener"
        )

    if settings.telegram_session_string:
        session = StringSession(settings.telegram_session_string)
    else:
        directory = session_dir or settings.db_path.parent
        directory.mkdir(parents=True, exist_ok=True)
        session = str(directory / settings.telegram_session_name)

    client = TelegramClient(session, settings.telegram_api_id, settings.telegram_api_hash)
    return client


async def ensure_authorized(client) -> None:
    """Connect and assert the session is authorized. We never prompt for a code
    inside the service — that happens once via ``scripts/gen_session.py``.
    """

    if not client.is_connected():
        await client.connect()
    if not await client.is_user_authorized():
        raise RuntimeError(
            "Telegram session is not authorized. Generate one via scripts/gen_session.py."
        )


async def resolve_channels(client, channels: Iterable[str | int]) -> list[Any]:
    """Resolve channel identifiers to Telethon entities. Skips ones that fail."""

    resolved = []
    for channel in channels:
        try:
            entity = await client.get_entity(channel)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "telegram_channel_resolve_failed",
                extra={"channel": str(channel), "error": str(exc)},
            )
            continue
        resolved.append(entity)
    return resolved


def channel_url(entity: Any) -> str:
    username = getattr(entity, "username", None)
    if username:
        return f"https://t.me/{username}"
    cid = getattr(entity, "id", None)
    if cid is None:
        return "tg://entity"
    return f"https://t.me/c/{cid}"


def channel_title(entity: Any) -> str:
    return (
        getattr(entity, "title", None)
        or getattr(entity, "username", None)
        or str(getattr(entity, "id", "unknown"))
    )
