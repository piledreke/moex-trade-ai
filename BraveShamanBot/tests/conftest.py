"""Shared pytest fixtures.

We make sure tests never touch the user's real .env or real DB by forcing the
Polza mock on and pointing every file path at a tmp_path.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

# Force env defaults *before* importing app.config.
os.environ.setdefault("ENABLE_POLZA_MOCK", "true")
os.environ.setdefault("ENABLE_TELEGRAM", "false")
os.environ.setdefault("ENABLE_HTTP", "false")
os.environ.setdefault("TELEGRAM_API_ID", "0")
os.environ.setdefault("TELEGRAM_API_HASH", "")
os.environ.setdefault("POLZA_API_KEY", "")
os.environ.setdefault("DB_PATH", str(Path(__file__).parent / "_unused.sqlite3"))

# Make `app` importable when pytest is run from repo root.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def repository(tmp_path: Path):
    from app.processing.ticker_extractor import TICKERS
    from app.storage.db import Database
    from app.storage.repository import NewsRepository

    db_path = tmp_path / "test.sqlite3"
    db = Database(db_path)
    await db.connect()
    repo = NewsRepository(db)
    await repo.seed_tickers(TICKERS)
    try:
        yield repo
    finally:
        await db.close()


@pytest.fixture
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()
