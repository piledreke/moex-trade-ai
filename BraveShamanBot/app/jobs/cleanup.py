"""Periodic cleanup: delete posts older than RETENTION_DAYS, then VACUUM.

VACUUM is best-effort: it must not be run inside an open transaction and any
failure is logged as a warning instead of crashing the service.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from app.config import settings
from app.storage.repository import NewsRepository

logger = logging.getLogger(__name__)


@dataclass
class CleanupResult:
    deleted_posts: int
    vacuum_ok: bool


async def run_cleanup(repository: NewsRepository, retention_days: int | None = None) -> CleanupResult:
    days = max(1, int(retention_days if retention_days is not None else settings.retention_days))
    deleted = 0
    try:
        deleted = await repository.delete_old_posts(days)
        logger.info("cleanup_deleted", extra={"deleted_posts": deleted, "retention_days": days})
    except Exception as exc:  # noqa: BLE001
        logger.warning("cleanup_delete_failed", extra={"error": str(exc)})

    vacuum_ok = True
    try:
        await repository.vacuum()
        logger.info("cleanup_vacuum_ok")
    except Exception as exc:  # noqa: BLE001
        vacuum_ok = False
        logger.warning("cleanup_vacuum_failed", extra={"error": str(exc)})

    return CleanupResult(deleted_posts=deleted, vacuum_ok=vacuum_ok)


def schedule_cleanup(scheduler, repository: NewsRepository, retention_days: int | None = None) -> None:
    """Attach a daily cleanup job to an already-built APScheduler instance."""

    async def _job() -> None:
        try:
            await run_cleanup(repository, retention_days=retention_days)
        except Exception as exc:  # noqa: BLE001
            logger.exception("cleanup_job_unhandled", extra={"error": str(exc)})

    scheduler.add_job(
        _job,
        trigger="interval",
        hours=24,
        next_run_time=None,
        id="cleanup_daily",
        replace_existing=True,
    )
    logger.info("cleanup_job_scheduled", extra={"retention_days": retention_days or settings.retention_days})
