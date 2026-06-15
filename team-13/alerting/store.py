"""SQLite storage for active alerts and alert history."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import config
from alerting.schemas import ActiveAlertRecord, AlertIntentBrief, MegaAlertBufferRecord, PlannedAlert
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


def _now_iso() -> str:
    return datetime.now(MSK).isoformat()


class AlertStore:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or config.LEDGER_DB_PATH
        Ledger(self.db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        mode = config.SQLITE_JOURNAL_MODE
        if mode not in ("WAL", "DELETE", "TRUNCATE", "MEMORY"):
            mode = "WAL"
        conn.execute(f"PRAGMA journal_mode={mode}")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def log_history(
        self,
        event: str,
        *,
        alert_id: str | None = None,
        secid: str | None = None,
        payload: dict | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO alert_history (ts, alert_id, secid, event, payload_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (_now_iso(), alert_id, secid, event, json.dumps(payload or {}, ensure_ascii=False)),
            )

    def get_active_alerts(self, secid: str | None = None) -> list[ActiveAlertRecord]:
        with self._connect() as conn:
            if secid:
                rows = conn.execute(
                    """
                    SELECT * FROM active_alerts
                    WHERE status = 'active' AND secid = ?
                    ORDER BY priority DESC, updated_at DESC
                    """,
                    (secid.upper(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM active_alerts
                    WHERE status = 'active'
                    ORDER BY priority DESC, updated_at DESC
                    """
                ).fetchall()
        return [self._row_to_alert(r) for r in rows]

    def count_active_alerts(self, secid: str | None = None) -> int:
        with self._connect() as conn:
            if secid:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM active_alerts WHERE status='active' AND secid=?",
                    (secid.upper(),),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM active_alerts WHERE status='active'"
                ).fetchone()
        return int(row["c"]) if row else 0

    def cancel_alerts_for_secid(self, secid: str, reason: str = "replaced") -> int:
        now = _now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT alert_id FROM active_alerts WHERE secid=? AND status='active'",
                (secid.upper(),),
            ).fetchall()
            conn.execute(
                """
                UPDATE active_alerts SET status='canceled', updated_at=?
                WHERE secid=? AND status='active'
                """,
                (now, secid.upper()),
            )
        for r in rows:
            self.log_history("canceled", alert_id=r["alert_id"], secid=secid.upper(), payload={"reason": reason})
        return len(rows)

    def expire_stale_alerts(self) -> int:
        now = _now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT alert_id, secid FROM active_alerts
                WHERE status='active' AND expires_at < ?
                """,
                (now,),
            ).fetchall()
            conn.execute(
                """
                UPDATE active_alerts SET status='expired', updated_at=?
                WHERE status='active' AND expires_at < ?
                """,
                (now, now),
            )
        for r in rows:
            self.log_history("expired", alert_id=r["alert_id"], secid=r["secid"])
        return len(rows)

    def replace_alerts_for_secid(
        self,
        secid: str,
        planned: list[PlannedAlert],
        *,
        default_ttl_minutes: int | None = None,
    ) -> list[str]:
        secid = secid.upper()
        self.cancel_alerts_for_secid(secid, reason="replan")
        ttl_default = default_ttl_minutes or config.ALERT_DEFAULT_TTL_MINUTES
        max_alerts = config.MAX_ACTIVE_ALERTS_PER_TICKER
        planned = planned[:max_alerts]
        ids: list[str] = []
        now = datetime.now(MSK)
        with self._connect() as conn:
            for alert in planned:
                alert_id = uuid.uuid4().hex[:16]
                expires = now + timedelta(minutes=max(1, alert.ttl_minutes or ttl_default))
                condition = {
                    "required_confirmations": alert.required_confirmations,
                }
                if alert.alert_type == "COVER_PRESSURE" and str(alert.direction).upper() == "S":
                    condition["position_side"] = "short"
                intent_payload = None
                if alert.intent is not None:
                    intent_payload = json.dumps(
                        alert.intent.model_dump(mode="json"), ensure_ascii=False
                    )
                conn.execute(
                    """
                    INSERT INTO active_alerts (
                        alert_id, secid, alert_type, direction,
                        price_from, price_to, trigger_above, trigger_below,
                        condition_json, intent_json, priority, reason,
                        created_at, updated_at, expires_at, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')
                    """,
                    (
                        alert_id,
                        secid,
                        alert.alert_type,
                        alert.direction,
                        alert.price_from,
                        alert.price_to,
                        alert.trigger_above,
                        alert.trigger_below,
                        json.dumps(condition, ensure_ascii=False),
                        intent_payload,
                        alert.priority,
                        alert.reason,
                        now.isoformat(),
                        now.isoformat(),
                        expires.isoformat(),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO alert_history (ts, alert_id, secid, event, payload_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        now.isoformat(),
                        alert_id,
                        secid,
                        "created",
                        json.dumps(alert.model_dump(mode="json"), ensure_ascii=False),
                    ),
                )
                ids.append(alert_id)
        return ids

    def mark_triggered(self, alert_id: str, *, one_shot: bool = False) -> None:
        now = _now_iso()
        status = "triggered" if one_shot else "active"
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE active_alerts
                SET last_triggered_at=?, updated_at=?, status=?
                WHERE alert_id=?
                """,
                (now, now, status, alert_id),
            )
            row = conn.execute(
                "SELECT secid FROM active_alerts WHERE alert_id=?", (alert_id,)
            ).fetchone()
        self.log_history("triggered", alert_id=alert_id, secid=row["secid"] if row else None)

    def get_last_replan_ts(self) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT ts FROM alert_history
                WHERE event='replan_complete'
                ORDER BY id DESC LIMIT 1
                """
            ).fetchone()
        return row["ts"] if row else None

    def set_last_replan_ts(self) -> None:
        self.log_history("replan_complete", payload={"ts": _now_iso()})

    def get_replan_epoch(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM alert_replan_meta WHERE key='replan_epoch'"
            ).fetchone()
        if not row:
            return 0
        try:
            return int(row["value"])
        except (TypeError, ValueError):
            return 0

    def request_replan_secid(self, secid: str) -> None:
        secid = secid.upper()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM alert_replan_meta WHERE key='replan_request_secids'"
            ).fetchone()
        pending: list[str] = []
        if row and row["value"]:
            pending = [
                s.strip().upper()
                for s in str(row["value"]).split(",")
                if s.strip()
            ]
        if secid not in pending:
            pending.append(secid)
        value = ",".join(pending)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO alert_replan_meta (key, value) VALUES ('replan_request_secids', ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (value,),
            )

    def pop_replan_requests(self) -> list[str]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM alert_replan_meta WHERE key='replan_request_secids'"
            ).fetchone()
        if not row or not row["value"]:
            return []
        raw = str(row["value"]).strip()
        if not raw:
            return []
        secids = [s.strip().upper() for s in raw.split(",") if s.strip()]
        with self._connect() as conn:
            conn.execute("DELETE FROM alert_replan_meta WHERE key='replan_request_secids'")
        return secids

    def bump_replan_epoch(self) -> int:
        current = self.get_replan_epoch()
        new_epoch = current + 1
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO alert_replan_meta (key, value) VALUES ('replan_epoch', ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (str(new_epoch),),
            )
            conn.execute(
                """
                INSERT INTO alert_replan_meta (key, value) VALUES ('replan_last_ts', ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (now,),
            )
        return new_epoch

    def append_mega_alert(
        self,
        secid: str,
        alert_type: str,
        bar_ts: str,
        *,
        tier: str = "buffer",
        payload: dict | None = None,
    ) -> int | None:
        secid = secid.upper()
        if not bar_ts:
            bar_ts = _now_iso()
        epoch = self.get_replan_epoch()
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO mega_alert_buffer (
                    secid, alert_type, bar_ts, detected_at, replan_epoch,
                    tier, status, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    secid,
                    alert_type,
                    bar_ts,
                    now,
                    epoch,
                    tier,
                    json.dumps(payload or {}, ensure_ascii=False),
                ),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                """
                SELECT id FROM mega_alert_buffer
                WHERE secid=? AND alert_type=? AND bar_ts=?
                """,
                (secid, alert_type, bar_ts),
            ).fetchone()
        return int(row["id"]) if row else None

    def get_pending_mega_alerts(
        self,
        secid: str,
        *,
        since_epoch: int | None = None,
        limit: int | None = None,
    ) -> list[MegaAlertBufferRecord]:
        secid = secid.upper()
        lim = limit or config.MEGA_ALERT_BUFFER_MAX_PER_TICKER
        epoch = since_epoch if since_epoch is not None else max(0, self.get_replan_epoch() - 1)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM mega_alert_buffer
                WHERE secid=? AND status='pending' AND replan_epoch >= ?
                ORDER BY detected_at ASC
                LIMIT ?
                """,
                (secid, epoch, lim),
            ).fetchall()
        return [self._row_to_mega(r) for r in rows]

    def mark_mega_delivered(self, ids: list[int], wake_event_id: int | None = None) -> None:
        if not ids:
            return
        placeholders = ",".join("?" * len(ids))
        with self._connect() as conn:
            conn.execute(
                f"""
                UPDATE mega_alert_buffer
                SET status='delivered', wake_event_id=?
                WHERE id IN ({placeholders})
                """,
                (wake_event_id, *ids),
            )

    def expire_mega_before_epoch(self, epoch: int) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE mega_alert_buffer
                SET status='expired'
                WHERE status='pending' AND replan_epoch < ?
                """,
                (epoch,),
            )
        return int(cur.rowcount or 0)

    def purge_stale_mega_alerts(self, ttl_hours: int | None = None) -> int:
        hours = ttl_hours if ttl_hours is not None else config.MEGA_ALERT_BUFFER_TTL_HOURS
        cutoff = (datetime.now(MSK) - timedelta(hours=max(1, hours))).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE mega_alert_buffer
                SET status='expired'
                WHERE status='pending' AND detected_at < ?
                """,
                (cutoff,),
            )
        return int(cur.rowcount or 0)

    def mega_alert_records_to_payload(
        self, records: list[MegaAlertBufferRecord]
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in records:
            out.append(
                {
                    "id": r.id,
                    "alert_type": r.alert_type,
                    "bar_ts": r.bar_ts,
                    "detected_at": r.detected_at,
                    "tier": r.tier,
                    "replan_epoch": r.replan_epoch,
                    **(r.payload_json or {}),
                }
            )
        return out

    def get_sticky_thesis(self, secid: str) -> AlertIntentBrief | None:
        from alerting.intent_brief import parse_intent_brief

        raw = Ledger(self.db_path).get_sticky_thesis(secid)
        return parse_intent_brief(raw)

    def upsert_sticky_thesis(
        self,
        secid: str,
        brief: AlertIntentBrief,
        *,
        cycle_id: str | None = None,
    ) -> None:
        Ledger(self.db_path).upsert_sticky_thesis(
            secid,
            brief.model_dump(mode="json"),
            cycle_id=cycle_id,
        )

    @staticmethod
    def _row_to_mega(row: sqlite3.Row) -> MegaAlertBufferRecord:
        payload: dict[str, Any] = {}
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except json.JSONDecodeError:
            pass
        return MegaAlertBufferRecord(
            id=row["id"],
            secid=row["secid"],
            alert_type=row["alert_type"],
            bar_ts=row["bar_ts"],
            detected_at=row["detected_at"],
            replan_epoch=int(row["replan_epoch"] or 0),
            tier=row["tier"] or "buffer",
            status=row["status"] or "pending",
            wake_event_id=row["wake_event_id"],
            payload_json=payload,
        )

    @staticmethod
    def _row_to_alert(row: sqlite3.Row) -> ActiveAlertRecord:
        condition = {}
        try:
            condition = json.loads(row["condition_json"] or "{}")
        except json.JSONDecodeError:
            pass
        intent: AlertIntentBrief | None = None
        if "intent_json" in row.keys() and row["intent_json"]:
            try:
                intent = AlertIntentBrief.model_validate(json.loads(row["intent_json"]))
            except Exception:
                intent = None
        return ActiveAlertRecord(
            id=row["id"],
            alert_id=row["alert_id"],
            secid=row["secid"],
            alert_type=row["alert_type"],
            direction=row["direction"],
            price_from=row["price_from"],
            price_to=row["price_to"],
            trigger_above=row["trigger_above"],
            trigger_below=row["trigger_below"],
            condition_json=condition,
            intent_json=intent,
            priority=row["priority"],
            reason=row["reason"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            expires_at=row["expires_at"],
            status=row["status"],
            last_triggered_at=row["last_triggered_at"],
        )
