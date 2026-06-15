"""Async repository over the SQLite schema.

All writes serialize through `Database.lock()` so they can't interleave; reads
are free to run concurrently."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Iterable, Sequence

from app.processing.composite import dedupe_post_signals
from app.storage.db import Database
from app.storage.models import (
    Blogger,
    NewsItem,
    PostInput,
    StoredPost,
    StoredSignal,
    Ticker,
)

logger = logging.getLogger(__name__)


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class NewsRepository:
    """Async, thin SQL wrapper. No business logic lives here."""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ---------------- tickers ----------------

    async def seed_tickers(self, tickers: dict[str, str]) -> None:
        conn = await self._db.connection()
        async with self._db.lock():
            await conn.executemany(
                "INSERT OR IGNORE INTO tickers(symbol, company_name) VALUES (?, ?)",
                [(symbol.upper(), name) for symbol, name in tickers.items()],
            )
            await conn.commit()

    async def list_tickers(self) -> list[Ticker]:
        conn = await self._db.connection()
        async with conn.execute(
            "SELECT id, symbol, company_name FROM tickers ORDER BY symbol"
        ) as cursor:
            rows = await cursor.fetchall()
        return [Ticker(id=row["id"], symbol=row["symbol"], company_name=row["company_name"]) for row in rows]

    async def get_ticker_ids(self, symbols: Iterable[str]) -> dict[str, int]:
        symbols = [s.upper() for s in symbols]
        if not symbols:
            return {}
        conn = await self._db.connection()
        placeholders = ",".join("?" * len(symbols))
        query = f"SELECT id, symbol FROM tickers WHERE symbol IN ({placeholders})"
        async with conn.execute(query, symbols) as cursor:
            rows = await cursor.fetchall()
        return {row["symbol"]: row["id"] for row in rows}

    # ---------------- bloggers ----------------

    async def upsert_blogger(
        self,
        channel_name: str,
        channel_url: str,
        reputation_score: float | None = None,
    ) -> int:
        conn = await self._db.connection()
        async with self._db.lock():
            await conn.execute(
                """
                INSERT INTO bloggers(channel_name, channel_url, reputation_score)
                VALUES (?, ?, COALESCE(?, 1.0))
                ON CONFLICT(channel_url) DO UPDATE SET
                    channel_name = excluded.channel_name,
                    reputation_score = COALESCE(?, bloggers.reputation_score),
                    updated_at = CURRENT_TIMESTAMP
                """,
                (channel_name, channel_url, reputation_score, reputation_score),
            )
            await conn.commit()
            async with conn.execute(
                "SELECT id FROM bloggers WHERE channel_url = ?", (channel_url,)
            ) as cursor:
                row = await cursor.fetchone()
        return int(row["id"])

    async def list_bloggers(self) -> list[Blogger]:
        conn = await self._db.connection()
        async with conn.execute(
            "SELECT id, channel_name, channel_url, reputation_score, created_at, updated_at "
            "FROM bloggers ORDER BY channel_name"
        ) as cursor:
            rows = await cursor.fetchall()
        return [Blogger(**dict(row)) for row in rows]

    # ---------------- posts ----------------

    async def post_exists(self, blogger_id: int, message_id: int) -> bool:
        conn = await self._db.connection()
        async with conn.execute(
            "SELECT 1 FROM posts WHERE blogger_id = ? AND message_id = ? LIMIT 1",
            (blogger_id, message_id),
        ) as cursor:
            row = await cursor.fetchone()
        return row is not None

    async def insert_post(self, payload: PostInput) -> int | None:
        """Insert a post (and its ticker links) atomically.

        Returns the new post_id, or None if the (blogger_id, message_id) pair
        already exists (idempotent behaviour).
        """

        conn = await self._db.connection()
        async with self._db.lock():
            cursor = await conn.execute(
                """
                INSERT OR IGNORE INTO posts (
                    blogger_id, message_id, timestamp,
                    raw_text, transcribed_audio_text, vision_analysis_text,
                    final_llm_summary, is_financial, sentiment_score, importance_score,
                    source_url, has_audio, has_video, has_photo,
                    processing_status, processing_error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.blogger_id,
                    payload.message_id,
                    _iso(payload.timestamp),
                    payload.raw_text,
                    payload.transcribed_audio_text,
                    payload.vision_analysis_text,
                    payload.final_llm_summary,
                    int(payload.is_financial),
                    payload.sentiment_score,
                    payload.importance_score,
                    payload.source_url,
                    int(payload.has_audio),
                    int(payload.has_video),
                    int(payload.has_photo),
                    payload.processing_status,
                    payload.processing_error,
                ),
            )
            if cursor.rowcount == 0:
                await conn.commit()
                return None
            post_id = cursor.lastrowid

            if payload.tickers:
                symbols = [m.symbol.upper() for m in payload.tickers]
                placeholders = ",".join("?" * len(symbols))
                async with conn.execute(
                    f"SELECT id, symbol FROM tickers WHERE symbol IN ({placeholders})",
                    symbols,
                ) as ticker_cursor:
                    ticker_rows = await ticker_cursor.fetchall()
                symbol_to_id = {row["symbol"]: row["id"] for row in ticker_rows}

                pairs: list[tuple[int, int, float, str]] = []
                for mention in payload.tickers:
                    ticker_id = symbol_to_id.get(mention.symbol.upper())
                    if ticker_id is None:
                        continue
                    pairs.append((post_id, ticker_id, mention.confidence, mention.mention_source))
                if pairs:
                    await conn.executemany(
                        "INSERT OR IGNORE INTO post_tickers(post_id, ticker_id, confidence, mention_source) "
                        "VALUES (?, ?, ?, ?)",
                        pairs,
                    )

            if payload.signals:
                rows_sig = []
                for sig in dedupe_post_signals(payload.signals):
                    sym = sig.ticker.strip().upper()
                    if not sym:
                        continue
                    rows_sig.append(
                        (
                            post_id,
                            sym,
                            sig.action,
                            sig.entry_low,
                            sig.entry_high,
                            sig.target_price,
                            sig.stop_loss,
                            sig.timeframe,
                            sig.confidence,
                            sig.manipulation_risk,
                            sig.post_type,
                            sig.excerpt,
                        )
                    )
                if rows_sig:
                    await conn.executemany(
                        """
                        INSERT INTO post_signals (
                            post_id, ticker, action,
                            entry_low, entry_high, target_price, stop_loss,
                            timeframe, confidence, manipulation_risk, post_type, excerpt
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(post_id, ticker) DO UPDATE SET
                            action = excluded.action,
                            entry_low = excluded.entry_low,
                            entry_high = excluded.entry_high,
                            target_price = excluded.target_price,
                            stop_loss = excluded.stop_loss,
                            timeframe = excluded.timeframe,
                            confidence = excluded.confidence,
                            manipulation_risk = excluded.manipulation_risk,
                            post_type = excluded.post_type,
                            excerpt = excluded.excerpt
                        """,
                        rows_sig,
                    )

            await conn.commit()
            return int(post_id)

    async def posts_count(self) -> int:
        conn = await self._db.connection()
        async with conn.execute("SELECT COUNT(*) AS c FROM posts") as cursor:
            row = await cursor.fetchone()
        return int(row["c"]) if row else 0

    async def signals_count(self) -> int:
        conn = await self._db.connection()
        try:
            async with conn.execute("SELECT COUNT(*) AS c FROM post_signals") as cursor:
                row = await cursor.fetchone()
            return int(row["c"]) if row else 0
        except Exception:
            return -1

    async def post_signals_table_ok(self) -> bool:
        conn = await self._db.connection()
        try:
            async with conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='post_signals' LIMIT 1"
            ) as cursor:
                return await cursor.fetchone() is not None
        except Exception:
            return False

    async def last_post_timestamp(self) -> datetime | None:
        conn = await self._db.connection()
        async with conn.execute(
            "SELECT MAX(timestamp) AS ts FROM posts"
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        return _parse_iso(row["ts"])

    # ---------------- retrieval ----------------

    async def fetch_recent_by_ticker(self, symbol: str, hours: int, limit: int = 200) -> list[NewsItem]:
        conn = await self._db.connection()
        hours = max(1, int(hours))
        symbol = symbol.upper()
        async with conn.execute(
            """
            SELECT
                p.id AS post_id,
                p.timestamp,
                p.final_llm_summary,
                p.sentiment_score,
                p.importance_score,
                p.source_url,
                b.channel_name,
                b.channel_url,
                b.reputation_score,
                t.symbol
            FROM posts p
            JOIN bloggers b ON p.blogger_id = b.id
            JOIN post_tickers pt ON pt.post_id = p.id
            JOIN tickers t ON pt.ticker_id = t.id
            WHERE t.symbol = ?
              AND p.timestamp >= datetime('now', ?)
            ORDER BY p.timestamp DESC
            LIMIT ?
            """,
            (symbol, f"-{hours} hours", int(limit)),
        ) as cursor:
            rows = await cursor.fetchall()
        items: list[NewsItem] = []
        for row in rows:
            ts = _parse_iso(row["timestamp"])
            if ts is None:
                continue
            items.append(
                NewsItem(
                    post_id=row["post_id"],
                    ticker=row["symbol"],
                    timestamp=ts,
                    channel_name=row["channel_name"],
                    channel_url=row["channel_url"],
                    reputation_score=row["reputation_score"],
                    final_llm_summary=row["final_llm_summary"],
                    sentiment_score=row["sentiment_score"],
                    importance_score=row["importance_score"],
                    source_url=row["source_url"],
                )
            )
        return items

    async def fetch_recent_signals(
        self,
        *,
        ticker: str | None = None,
        hours: int = 72,
        limit: int = 100,
        actions: Sequence[str] | None = None,
        min_confidence: float | None = None,
        exclude_none: bool = False,
    ) -> list[StoredSignal]:
        """Signals from composite (or legacy) analysis, newest posts first."""

        conn = await self._db.connection()
        hours = max(1, int(hours))
        limit = max(1, min(500, int(limit)))

        filters = ["p.timestamp >= datetime('now', ?)"]
        params: list[object] = [f"-{hours} hours"]
        if ticker and (sym := ticker.strip().upper()):
            filters.append("ps.ticker = ?")
            params.append(sym)
        if actions:
            normalized = [a.strip().upper() for a in actions if a and a.strip()]
            if normalized:
                placeholders = ",".join("?" * len(normalized))
                filters.append(f"ps.action IN ({placeholders})")
                params.extend(normalized)
        if exclude_none:
            filters.append("ps.action != 'NONE'")
        if min_confidence is not None:
            filters.append("(ps.confidence IS NULL OR ps.confidence >= ?)")
            params.append(float(min_confidence))

        where_sql = " AND ".join(filters)
        query = f"""
            SELECT
                ps.id AS signal_id,
                p.id AS post_id,
                p.timestamp,
                b.channel_name,
                b.channel_url,
                b.reputation_score,
                ps.ticker,
                ps.action,
                ps.entry_low,
                ps.entry_high,
                ps.target_price,
                ps.stop_loss,
                ps.timeframe,
                ps.confidence,
                ps.manipulation_risk,
                ps.post_type,
                ps.excerpt,
                p.source_url,
                p.final_llm_summary
            FROM post_signals ps
            JOIN posts p ON ps.post_id = p.id
            JOIN bloggers b ON p.blogger_id = b.id
            WHERE {where_sql}
            ORDER BY p.timestamp DESC, ps.id DESC
            LIMIT ?
        """
        params.append(limit)

        async with conn.execute(query, params) as cursor:
            rows = await cursor.fetchall()

        out: list[StoredSignal] = []
        for row in rows:
            ts = _parse_iso(row["timestamp"])
            if ts is None:
                continue
            out.append(
                StoredSignal(
                    signal_id=int(row["signal_id"]),
                    post_id=int(row["post_id"]),
                    timestamp=ts,
                    channel_name=row["channel_name"],
                    channel_url=row["channel_url"],
                    reputation_score=float(row["reputation_score"]),
                    ticker=row["ticker"],
                    action=row["action"],
                    entry_low=row["entry_low"],
                    entry_high=row["entry_high"],
                    target_price=row["target_price"],
                    stop_loss=row["stop_loss"],
                    timeframe=row["timeframe"],
                    confidence=row["confidence"],
                    manipulation_risk=row["manipulation_risk"],
                    post_type=row["post_type"],
                    excerpt=row["excerpt"],
                    source_url=row["source_url"],
                    final_llm_summary=row["final_llm_summary"],
                )
            )
        return out

    async def fetch_recent_window(self, hours: int) -> list[StoredPost]:
        """Return all posts in the last N hours, with their tickers."""

        conn = await self._db.connection()
        hours = max(1, int(hours))
        async with conn.execute(
            """
            SELECT
                p.id AS post_id,
                p.blogger_id,
                p.message_id,
                p.timestamp,
                p.raw_text,
                p.transcribed_audio_text,
                p.vision_analysis_text,
                p.final_llm_summary,
                p.sentiment_score,
                p.importance_score,
                p.source_url,
                p.is_financial,
                p.has_audio,
                p.has_video,
                p.has_photo,
                b.channel_name,
                b.channel_url,
                b.reputation_score
            FROM posts p
            JOIN bloggers b ON p.blogger_id = b.id
            WHERE p.timestamp >= datetime('now', ?)
            ORDER BY p.timestamp DESC
            """,
            (f"-{hours} hours",),
        ) as cursor:
            post_rows = await cursor.fetchall()

        if not post_rows:
            return []

        post_ids = [row["post_id"] for row in post_rows]
        placeholders = ",".join("?" * len(post_ids))
        async with conn.execute(
            f"""
            SELECT pt.post_id, t.symbol
            FROM post_tickers pt
            JOIN tickers t ON t.id = pt.ticker_id
            WHERE pt.post_id IN ({placeholders})
            """,
            post_ids,
        ) as cursor:
            link_rows = await cursor.fetchall()

        tickers_by_post: dict[int, list[str]] = {}
        for row in link_rows:
            tickers_by_post.setdefault(row["post_id"], []).append(row["symbol"])

        out: list[StoredPost] = []
        for row in post_rows:
            ts = _parse_iso(row["timestamp"])
            if ts is None:
                continue
            out.append(
                StoredPost(
                    post_id=row["post_id"],
                    blogger_id=row["blogger_id"],
                    channel_name=row["channel_name"],
                    channel_url=row["channel_url"],
                    reputation_score=row["reputation_score"],
                    message_id=row["message_id"],
                    timestamp=ts,
                    final_llm_summary=row["final_llm_summary"],
                    raw_text=row["raw_text"],
                    transcribed_audio_text=row["transcribed_audio_text"],
                    vision_analysis_text=row["vision_analysis_text"],
                    sentiment_score=row["sentiment_score"],
                    importance_score=row["importance_score"],
                    source_url=row["source_url"],
                    is_financial=bool(row["is_financial"]),
                    has_audio=bool(row["has_audio"]),
                    has_video=bool(row["has_video"]),
                    has_photo=bool(row["has_photo"]),
                    tickers=tickers_by_post.get(row["post_id"], []),
                )
            )
        return out

    async def search_fts(self, query: str, hours: int, limit: int) -> list[StoredPost]:
        """Run FTS5 MATCH if available, else LIKE fallback."""

        conn = await self._db.connection()
        hours = max(1, int(hours))
        limit = max(1, int(limit))
        rows: Sequence = []
        if self._db.fts_enabled:
            try:
                async with conn.execute(
                    """
                    SELECT p.id AS post_id, p.blogger_id, p.message_id, p.timestamp,
                           p.raw_text, p.transcribed_audio_text, p.vision_analysis_text,
                           p.final_llm_summary, p.sentiment_score, p.importance_score,
                           p.source_url, p.is_financial,
                           p.has_audio, p.has_video, p.has_photo,
                           b.channel_name, b.channel_url, b.reputation_score
                    FROM posts_fts f
                    JOIN posts p ON p.id = f.rowid
                    JOIN bloggers b ON p.blogger_id = b.id
                    WHERE f MATCH ?
                      AND p.timestamp >= datetime('now', ?)
                    ORDER BY p.timestamp DESC
                    LIMIT ?
                    """,
                    (query, f"-{hours} hours", limit),
                ) as cursor:
                    rows = await cursor.fetchall()
            except Exception as exc:  # noqa: BLE001
                logger.warning("fts_search_failed_fallback_like", extra={"error": str(exc)})
                rows = []

        if not rows:
            like = f"%{query.strip()}%"
            async with conn.execute(
                """
                SELECT p.id AS post_id, p.blogger_id, p.message_id, p.timestamp,
                       p.raw_text, p.transcribed_audio_text, p.vision_analysis_text,
                       p.final_llm_summary, p.sentiment_score, p.importance_score,
                       p.source_url, p.is_financial,
                       p.has_audio, p.has_video, p.has_photo,
                       b.channel_name, b.channel_url, b.reputation_score
                FROM posts p
                JOIN bloggers b ON p.blogger_id = b.id
                WHERE (p.final_llm_summary LIKE ?
                       OR p.raw_text LIKE ?
                       OR p.transcribed_audio_text LIKE ?
                       OR p.vision_analysis_text LIKE ?)
                  AND p.timestamp >= datetime('now', ?)
                ORDER BY p.timestamp DESC
                LIMIT ?
                """,
                (like, like, like, like, f"-{hours} hours", limit),
            ) as cursor:
                rows = await cursor.fetchall()

        if not rows:
            return []

        post_ids = [row["post_id"] for row in rows]
        placeholders = ",".join("?" * len(post_ids))
        async with conn.execute(
            f"""
            SELECT pt.post_id, t.symbol
            FROM post_tickers pt
            JOIN tickers t ON t.id = pt.ticker_id
            WHERE pt.post_id IN ({placeholders})
            """,
            post_ids,
        ) as cursor:
            link_rows = await cursor.fetchall()
        tickers_by_post: dict[int, list[str]] = {}
        for row in link_rows:
            tickers_by_post.setdefault(row["post_id"], []).append(row["symbol"])

        out: list[StoredPost] = []
        for row in rows:
            ts = _parse_iso(row["timestamp"])
            if ts is None:
                continue
            out.append(
                StoredPost(
                    post_id=row["post_id"],
                    blogger_id=row["blogger_id"],
                    channel_name=row["channel_name"],
                    channel_url=row["channel_url"],
                    reputation_score=row["reputation_score"],
                    message_id=row["message_id"],
                    timestamp=ts,
                    final_llm_summary=row["final_llm_summary"],
                    raw_text=row["raw_text"],
                    transcribed_audio_text=row["transcribed_audio_text"],
                    vision_analysis_text=row["vision_analysis_text"],
                    sentiment_score=row["sentiment_score"],
                    importance_score=row["importance_score"],
                    source_url=row["source_url"],
                    is_financial=bool(row["is_financial"]),
                    has_audio=bool(row["has_audio"]),
                    has_video=bool(row["has_video"]),
                    has_photo=bool(row["has_photo"]),
                    tickers=tickers_by_post.get(row["post_id"], []),
                )
            )
        return out

    # ---------------- cleanup ----------------

    async def delete_old_posts(self, retention_days: int) -> int:
        conn = await self._db.connection()
        async with self._db.lock():
            cursor = await conn.execute(
                "DELETE FROM posts WHERE timestamp < datetime('now', ?)",
                (f"-{int(retention_days)} days",),
            )
            deleted = cursor.rowcount or 0
            await conn.commit()
        return int(deleted)

    async def vacuum(self) -> None:
        conn = await self._db.connection()
        async with self._db.lock():
            try:
                await conn.commit()
            except Exception:
                pass
            await conn.execute("VACUUM")
