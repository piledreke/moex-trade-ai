"""Async SQLite connection helper.

A single shared `aiosqlite.Connection` is fine for our workload: writes go
through a single-threaded event loop, and SQLite already serializes them. We
just need WAL + busy_timeout (set in migrations) so concurrent readers don't
block.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import aiosqlite

from app.storage.migrations import apply_pragmas, run_migrations

logger = logging.getLogger(__name__)


class Database:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()
        self._fts_enabled = False

    @property
    def fts_enabled(self) -> bool:
        return self._fts_enabled

    async def connect(self) -> aiosqlite.Connection:
        if self._conn is not None:
            return self._conn

        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(self.path)
        conn.row_factory = aiosqlite.Row
        await apply_pragmas(conn)
        self._fts_enabled = await run_migrations(conn)
        self._conn = conn
        logger.info(
            "db_connected",
            extra={"db_path": str(self.path), "fts_enabled": self._fts_enabled},
        )
        return conn

    async def close(self) -> None:
        if self._conn is not None:
            try:
                await self._conn.close()
            finally:
                self._conn = None

    def lock(self) -> asyncio.Lock:
        return self._lock

    async def connection(self) -> aiosqlite.Connection:
        if self._conn is None:
            return await self.connect()
        return self._conn
