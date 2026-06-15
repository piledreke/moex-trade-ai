"""Wake event bus over SQLite."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

import config
from alerting.schemas import WakeEventRecord
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


def _now_iso() -> str:
    return datetime.now(MSK).isoformat()


class WakeEventBus:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or config.LEDGER_DB_PATH
        Ledger(self.db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        mode = config.SQLITE_JOURNAL_MODE
        if mode not in ("WAL", "DELETE", "TRUNCATE", "MEMORY"):
            mode = "WAL"
        conn.execute(f"PRAGMA journal_mode={mode}")
        return conn

    def create_event(
        self,
        event_type: str,
        *,
        secid: str | None = None,
        priority: str = "MEDIUM",
        payload: dict | None = None,
        dedupe_minutes: int | None = None,
        bypass_cooldown: bool = False,
    ) -> int | None:
        """Create wake event; return id or None if deduped."""
        secid_u = secid.upper() if secid else None
        if bypass_cooldown or priority in ("HIGH", "CRITICAL"):
            cooldown = 0
        else:
            cooldown = (
                dedupe_minutes
                if dedupe_minutes is not None
                else config.ALERT_TRIGGER_COOLDOWN_MINUTES
            )
        if secid_u and self._recent_duplicate(event_type, secid_u, cooldown):
            return None
        ts = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO wake_events (ts, event_type, secid, priority, payload_json, status)
                VALUES (?, ?, ?, ?, ?, 'pending')
                """,
                (
                    ts,
                    event_type,
                    secid_u,
                    priority,
                    json.dumps(payload or {}, ensure_ascii=False),
                ),
            )
            return int(cur.lastrowid)

    def get_pending_events(self, limit: int | None = None) -> list[WakeEventRecord]:
        lim = limit or config.MAX_WAKE_EVENTS_PER_CYCLE
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM wake_events
                WHERE status='pending'
                ORDER BY
                    CASE priority
                        WHEN 'CRITICAL' THEN 0
                        WHEN 'HIGH' THEN 1
                        WHEN 'MEDIUM' THEN 2
                        ELSE 3
                    END,
                    id ASC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()
        return [self._row_to_event(r) for r in rows]

    def count_pending(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM wake_events WHERE status='pending'"
            ).fetchone()
        return int(row["c"]) if row else 0

    def mark_processed(self, event_ids: list[int]) -> None:
        if not event_ids:
            return
        now = _now_iso()
        placeholders = ",".join("?" * len(event_ids))
        with self._connect() as conn:
            conn.execute(
                f"""
                UPDATE wake_events SET status='processed', processed_at=?
                WHERE id IN ({placeholders})
                """,
                (now, *event_ids),
            )

    def mark_ignored(self, event_id: int, reason: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE wake_events SET status='ignored', processed_at=?, payload_json=?
                WHERE id=?
                """,
                (_now_iso(), json.dumps({"ignore_reason": reason}), event_id),
            )

    def recent_events(
        self,
        limit: int = 20,
        *,
        secid: str | None = None,
    ) -> list[WakeEventRecord]:
        with self._connect() as conn:
            if secid:
                rows = conn.execute(
                    """
                    SELECT * FROM wake_events WHERE secid=?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (secid.upper(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM wake_events ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_event(r) for r in rows]

    def _recent_duplicate(self, event_type: str, secid: str, minutes: int) -> bool:
        cutoff = (datetime.now(MSK) - timedelta(minutes=minutes)).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id FROM wake_events
                WHERE event_type=? AND secid=? AND ts >= ?
                AND status IN ('pending', 'processed')
                LIMIT 1
                """,
                (event_type, secid, cutoff),
            ).fetchone()
        return row is not None

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> WakeEventRecord:
        payload: dict[str, Any] = {}
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except json.JSONDecodeError:
            pass
        return WakeEventRecord(
            id=row["id"],
            ts=row["ts"],
            event_type=row["event_type"],
            secid=row["secid"],
            priority=row["priority"],
            payload_json=payload,
            status=row["status"],
            processed_at=row["processed_at"],
        )
