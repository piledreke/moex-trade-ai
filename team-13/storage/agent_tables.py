"""CRUD for agent-driven tables (schedule, theses, guardians, memory, regime)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import config
from agents.contracts import (
    AgentThesis,
    MarketRegime,
    NextWakePolicy,
    PositionGuardianPlan,
)

MSK = timezone(timedelta(hours=3))


def _now_iso() -> str:
    return datetime.now(MSK).isoformat()


class AgentTables:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or config.LEDGER_DB_PATH

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    # --- agent_schedule ---
    def upsert_schedule(
        self,
        *,
        secid: str | None,
        next_wake_at: str,
        policy: NextWakePolicy,
        source_agent: str,
        urgency: str = "NORMAL",
    ) -> None:
        key = (secid or "__portfolio__").upper()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_schedule (
                    schedule_key, secid, next_wake_at, policy_json,
                    source_agent, urgency_hint, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(schedule_key) DO UPDATE SET
                    next_wake_at=excluded.next_wake_at,
                    policy_json=excluded.policy_json,
                    source_agent=excluded.source_agent,
                    urgency_hint=excluded.urgency_hint,
                    updated_at=excluded.updated_at
                """,
                (
                    key,
                    secid.upper() if secid else None,
                    next_wake_at,
                    json.dumps(policy.model_dump(mode="json"), ensure_ascii=False),
                    source_agent,
                    policy.urgency_hint,
                    _now_iso(),
                ),
            )

    def list_due_schedules(self, before_iso: str | None = None) -> list[dict[str, Any]]:
        before = before_iso or _now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_schedule
                WHERE next_wake_at <= ?
                ORDER BY next_wake_at ASC
                """,
                (before,),
            ).fetchall()
        return [dict(r) for r in rows]

    def earliest_next_wake(self) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT MIN(next_wake_at) AS m FROM agent_schedule"
            ).fetchone()
        return row["m"] if row and row["m"] else None

    # --- agent_theses ---
    def save_thesis(self, thesis: AgentThesis, *, decision_id: str | None = None) -> str:
        thesis_id = uuid.uuid4().hex[:16]
        valid_until = (
            datetime.now(MSK) + timedelta(minutes=max(1, thesis.valid_until_minutes))
        ).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_theses (
                    thesis_id, secid, side, narrative,
                    confidence_initial, confidence_current,
                    invalidation_conditions_json, confirmation_conditions_json,
                    created_at, valid_until, status, related_decision_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """,
                (
                    thesis_id,
                    thesis.secid.upper(),
                    thesis.side,
                    thesis.narrative,
                    thesis.confidence,
                    thesis.confidence,
                    json.dumps(
                        [c.model_dump() for c in thesis.invalidation_conditions],
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        [c.model_dump() for c in thesis.confirmation_conditions],
                        ensure_ascii=False,
                    ),
                    _now_iso(),
                    valid_until,
                    decision_id,
                ),
            )
        return thesis_id

    def get_active_thesis(self, secid: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM agent_theses
                WHERE secid=? AND status='active'
                ORDER BY created_at DESC LIMIT 1
                """,
                (secid.upper(),),
            ).fetchone()
        return dict(row) if row else None

    def update_thesis_status(
        self, thesis_id: str, status: str, *, outcome: str | None = None
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE agent_theses
                SET status=?, outcome=?, last_checked_at=?
                WHERE thesis_id=?
                """,
                (status, outcome, _now_iso(), thesis_id),
            )

    def update_thesis_confidence(self, thesis_id: str, confidence: float) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE agent_theses
                SET confidence_current=?, last_checked_at=?
                WHERE thesis_id=?
                """,
                (confidence, _now_iso(), thesis_id),
            )

    def list_active_theses(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_theses WHERE status='active'"
            ).fetchall()
        return [dict(r) for r in rows]

    # --- position_guardians ---
    def upsert_guardian(
        self,
        *,
        position_id: str,
        secid: str,
        side: str,
        plan: PositionGuardianPlan,
        next_review_at: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO position_guardians (
                    position_id, secid, side, plan_json, updated_at, next_review_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(position_id) DO UPDATE SET
                    plan_json=excluded.plan_json,
                    updated_at=excluded.updated_at,
                    next_review_at=excluded.next_review_at
                """,
                (
                    position_id,
                    secid.upper(),
                    side,
                    json.dumps(plan.model_dump(mode="json"), ensure_ascii=False),
                    _now_iso(),
                    next_review_at,
                ),
            )

    def list_guardians_due(self, before_iso: str | None = None) -> list[dict[str, Any]]:
        before = before_iso or _now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM position_guardians
                WHERE next_review_at <= ?
                """,
                (before,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_guardian(self, position_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM position_guardians WHERE position_id=?",
                (position_id,),
            ).fetchone()
        return dict(row) if row else None

    # --- market_regime ---
    def save_market_regime(self, regime: MarketRegime) -> int:
        valid_until = (
            datetime.now(MSK) + timedelta(minutes=max(1, regime.valid_until_minutes))
        ).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO market_regime (
                    ts, regime, confidence, narrative, implications_json,
                    valid_until, policy_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _now_iso(),
                    regime.regime,
                    regime.confidence,
                    regime.narrative,
                    json.dumps(
                        regime.implications.model_dump(mode="json"),
                        ensure_ascii=False,
                    ),
                    valid_until,
                    json.dumps(
                        regime.next_wake_policy.model_dump(mode="json")
                        if regime.next_wake_policy
                        else {},
                        ensure_ascii=False,
                    ),
                ),
            )
            return int(cur.lastrowid)

    def get_latest_regime(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM market_regime ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return dict(row) if row else None

    # --- memory ---
    def write_short_term_memory(
        self,
        *,
        secid: str | None,
        agent_name: str,
        event_type: str,
        summary: str,
        payload: dict | None = None,
        relevance_decay_minutes: int = 120,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_short_term_memory (
                    ts, secid, agent_name, event_type, summary,
                    payload_json, relevance_decay_minutes
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _now_iso(),
                    secid.upper() if secid else None,
                    agent_name,
                    event_type,
                    summary,
                    json.dumps(payload or {}, ensure_ascii=False),
                    relevance_decay_minutes,
                ),
            )

    def write_long_term_memory(
        self,
        *,
        secid: str | None,
        lesson: str,
        evidence: dict | None = None,
        created_by_agent: str = "system",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_long_term_memory (
                    ts, secid, lesson, evidence_json, created_by_agent
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    _now_iso(),
                    secid.upper() if secid else None,
                    lesson,
                    json.dumps(evidence or {}, ensure_ascii=False),
                    created_by_agent,
                ),
            )

    def read_memory_compact(self, secid: str) -> dict[str, list[str]]:
        secid = secid.upper()
        with self._connect() as conn:
            short_rows = conn.execute(
                """
                SELECT summary FROM agent_short_term_memory
                WHERE secid=? OR secid IS NULL
                ORDER BY id DESC LIMIT 5
                """,
                (secid,),
            ).fetchall()
            lesson_rows = conn.execute(
                """
                SELECT lesson FROM agent_long_term_memory
                WHERE secid=? OR secid IS NULL
                ORDER BY id DESC LIMIT 5
                """,
                (secid,),
            ).fetchall()
            market_rows = conn.execute(
                """
                SELECT lesson FROM agent_long_term_memory
                WHERE secid IS NULL
                ORDER BY id DESC LIMIT 3
                """,
            ).fetchall()
        return {
            "recent_decisions": [r["summary"] for r in short_rows],
            "ticker_lessons": [r["lesson"] for r in lesson_rows if r["lesson"]],
            "market_lessons": [r["lesson"] for r in market_rows],
        }

    # --- llm_usage_log ---
    def log_llm_usage(self, component: str, model: str, *, blocked: bool = False) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO llm_usage_log (ts, component, model, blocked)
                VALUES (?, ?, ?, ?)
                """,
                (_now_iso(), component, model, 1 if blocked else 0),
            )

    def count_llm_calls_since(self, since_iso: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS c FROM llm_usage_log
                WHERE ts >= ? AND blocked=0
                """,
                (since_iso,),
            ).fetchone()
        return int(row["c"]) if row else 0
