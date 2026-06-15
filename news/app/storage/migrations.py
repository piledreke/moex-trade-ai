"""SQLite DDL: pragmas, tables, indexes, optional FTS5."""
from __future__ import annotations

import logging

import aiosqlite

logger = logging.getLogger(__name__)


PRAGMAS = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=NORMAL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA temp_store=MEMORY",
    "PRAGMA busy_timeout=5000",
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS bloggers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_name TEXT NOT NULL,
    channel_url TEXT NOT NULL UNIQUE,
    reputation_score REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tickers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL UNIQUE,
    company_name TEXT
);

CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    blogger_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,

    timestamp TEXT NOT NULL,

    raw_text TEXT,
    transcribed_audio_text TEXT,
    vision_analysis_text TEXT,

    final_llm_summary TEXT NOT NULL,

    is_financial INTEGER NOT NULL DEFAULT 1,
    sentiment_score REAL,
    importance_score REAL,

    source_url TEXT,

    has_audio INTEGER NOT NULL DEFAULT 0,
    has_video INTEGER NOT NULL DEFAULT 0,
    has_photo INTEGER NOT NULL DEFAULT 0,

    processing_status TEXT NOT NULL DEFAULT 'processed',
    processing_error TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (blogger_id) REFERENCES bloggers(id) ON DELETE CASCADE,

    UNIQUE(blogger_id, message_id)
);

CREATE TABLE IF NOT EXISTS post_tickers (
    post_id INTEGER NOT NULL,
    ticker_id INTEGER NOT NULL,

    confidence REAL NOT NULL DEFAULT 1.0,
    mention_source TEXT NOT NULL DEFAULT 'dictionary',

    PRIMARY KEY (post_id, ticker_id),

    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE,
    FOREIGN KEY (ticker_id) REFERENCES tickers(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_posts_timestamp ON posts(timestamp);
CREATE INDEX IF NOT EXISTS idx_posts_blogger_timestamp ON posts(blogger_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_post_tickers_ticker_id ON post_tickers(ticker_id);
CREATE INDEX IF NOT EXISTS idx_tickers_symbol ON tickers(symbol);
CREATE INDEX IF NOT EXISTS idx_posts_sentiment ON posts(sentiment_score);
CREATE INDEX IF NOT EXISTS idx_posts_importance ON posts(importance_score);
"""

# v2 — structured trading signals extracted by composite LLM
POST_SIGNALS_SQL = """
CREATE TABLE IF NOT EXISTS post_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL,
    ticker TEXT NOT NULL,

    action TEXT NOT NULL CHECK (action IN ('LONG', 'SHORT', 'HOLD', 'NONE')),

    entry_low REAL,
    entry_high REAL,

    target_price REAL,
    stop_loss REAL,

    timeframe TEXT,

    confidence REAL,
    manipulation_risk REAL,

    post_type TEXT,
    excerpt TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_post_signals_post ON post_signals(post_id);
CREATE INDEX IF NOT EXISTS idx_post_signals_ticker ON post_signals(ticker);
CREATE INDEX IF NOT EXISTS idx_post_signals_action ON post_signals(action);
"""

# v2.1 — one signal row per (post, ticker)
POST_SIGNALS_UNIQUE_SQL = """
DELETE FROM post_signals
WHERE id NOT IN (
    SELECT MIN(id) FROM post_signals GROUP BY post_id, ticker
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_post_signals_post_ticker ON post_signals(post_id, ticker);
"""


FTS5_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS posts_fts USING fts5(
    final_llm_summary,
    raw_text,
    transcribed_audio_text,
    vision_analysis_text,
    content='posts',
    content_rowid='id'
);

CREATE TRIGGER IF NOT EXISTS posts_ai AFTER INSERT ON posts BEGIN
    INSERT INTO posts_fts(rowid, final_llm_summary, raw_text, transcribed_audio_text, vision_analysis_text)
    VALUES (new.id, new.final_llm_summary, new.raw_text, new.transcribed_audio_text, new.vision_analysis_text);
END;

CREATE TRIGGER IF NOT EXISTS posts_ad AFTER DELETE ON posts BEGIN
    INSERT INTO posts_fts(posts_fts, rowid, final_llm_summary, raw_text, transcribed_audio_text, vision_analysis_text)
    VALUES('delete', old.id, old.final_llm_summary, old.raw_text, old.transcribed_audio_text, old.vision_analysis_text);
END;

CREATE TRIGGER IF NOT EXISTS posts_au AFTER UPDATE ON posts BEGIN
    INSERT INTO posts_fts(posts_fts, rowid, final_llm_summary, raw_text, transcribed_audio_text, vision_analysis_text)
    VALUES('delete', old.id, old.final_llm_summary, old.raw_text, old.transcribed_audio_text, old.vision_analysis_text);
    INSERT INTO posts_fts(rowid, final_llm_summary, raw_text, transcribed_audio_text, vision_analysis_text)
    VALUES (new.id, new.final_llm_summary, new.raw_text, new.transcribed_audio_text, new.vision_analysis_text);
END;
"""


async def apply_pragmas(conn: aiosqlite.Connection) -> None:
    for pragma in PRAGMAS:
        await conn.execute(pragma)


async def fts5_supported(conn: aiosqlite.Connection) -> bool:
    try:
        await conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS __fts5_probe USING fts5(content)"
        )
        await conn.execute("DROP TABLE IF EXISTS __fts5_probe")
        return True
    except Exception:  # noqa: BLE001
        return False


async def run_migrations(conn: aiosqlite.Connection) -> bool:
    """Apply pragmas, schema and (best-effort) FTS5 setup.

    Returns True if FTS5 is available and was created, False otherwise.
    """

    await apply_pragmas(conn)
    await conn.executescript(SCHEMA_SQL)

    try:
        await conn.executescript(POST_SIGNALS_SQL)
    except Exception as exc:  # noqa: BLE001
        logger.warning("post_signals_schema_failed", extra={"error": str(exc)})

    try:
        await conn.executescript(POST_SIGNALS_UNIQUE_SQL)
    except Exception as exc:  # noqa: BLE001
        logger.warning("post_signals_unique_index_failed", extra={"error": str(exc)})

    fts_ok = await fts5_supported(conn)
    if fts_ok:
        try:
            await conn.executescript(FTS5_SQL)
        except Exception as exc:  # noqa: BLE001
            logger.warning("fts5_setup_failed", extra={"error": str(exc)})
            fts_ok = False
    else:
        logger.warning("fts5_unavailable_runtime")

    await conn.commit()
    return fts_ok
