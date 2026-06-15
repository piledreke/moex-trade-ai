"""Decay and prune agent short-term memory rows."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import config
from storage.agent_tables import AgentTables

MSK = timezone(timedelta(hours=3))


def _parse_ts(ts: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=MSK)
        return dt.astimezone(MSK)
    except ValueError:
        return None


def memory_strength(
    *,
    base_importance: float = 1.0,
    age_days: float,
    reinforcement: float = 0.0,
) -> float:
    lam = config.MEMORY_DECAY_LAMBDA_PER_DAY
    return base_importance * math.exp(-lam * age_days) + reinforcement


def decay_and_archive(secid: str | None = None) -> int:
    """Remove weak or expired short-term memory rows. Returns rows deleted."""
    if not config.ENABLE_AGENT_JOURNAL:
        return 0
    threshold = config.MEMORY_STRENGTH_ARCHIVE_THRESHOLD
    now = datetime.now(MSK)
    deleted = 0
    tables = AgentTables()
    with tables._connect() as conn:
        if secid:
            rows = conn.execute(
                """
                SELECT id, ts, relevance_decay_minutes FROM agent_short_term_memory
                WHERE secid=?
                """,
                (secid.upper(),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, ts, relevance_decay_minutes FROM agent_short_term_memory"
            ).fetchall()
        for row in rows:
            ts = _parse_ts(row["ts"])
            if not ts:
                continue
            age_days = (now - ts).total_seconds() / 86400.0
            decay_mins = int(row["relevance_decay_minutes"] or 120)
            max_age_days = decay_mins / (60.0 * 24.0)
            strength = memory_strength(age_days=age_days)
            if age_days > max_age_days or strength < threshold:
                conn.execute(
                    "DELETE FROM agent_short_term_memory WHERE id=?",
                    (row["id"],),
                )
                deleted += 1
    return deleted
