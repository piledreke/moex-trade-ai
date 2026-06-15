"""Agent self-scheduling (next wake policies)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import config
from agents.contracts import NextWakePolicy
from storage.agent_tables import AgentTables

MSK = timezone(timedelta(hours=3))


class AgentScheduler:
    def __init__(self, tables: AgentTables | None = None, wake_bus=None):
        self.tables = tables or AgentTables()
        self.wake_bus = wake_bus

    def persist_policy(
        self,
        policy: NextWakePolicy,
        *,
        secid: str | None,
        source_agent: str,
    ) -> None:
        if not config.ENABLE_NEXT_WAKE_POLICY:
            return
        now = datetime.now(MSK)
        wake_at = self._policy_to_wake_at(policy, now)
        self.tables.upsert_schedule(
            secid=secid,
            next_wake_at=wake_at.isoformat(),
            policy=policy,
            source_agent=source_agent,
            urgency=policy.urgency_hint,
        )

    def _policy_to_wake_at(self, policy: NextWakePolicy, now: datetime) -> datetime:
        mins = policy.min_sleep_minutes
        max_mins = policy.max_sleep_minutes
        hint = (policy.urgency_hint or "MEDIUM").upper()
        if hint == "HIGH":
            mins = max(1, mins // 2)
        elif hint == "LOW":
            mins = max_mins
        else:
            mins = (mins + max_mins) // 2
        mins = min(mins, max_mins)
        return now + timedelta(minutes=mins)

    def compute_next_wake(self, now: datetime | None = None) -> datetime:
        now = now or datetime.now(MSK)
        if now.tzinfo is None:
            now = now.replace(tzinfo=MSK)
        else:
            now = now.astimezone(MSK)
        earliest = self.tables.earliest_next_wake()
        if earliest:
            try:
                dt = datetime.fromisoformat(earliest)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=MSK)
                if dt > now:
                    cap = now + timedelta(minutes=config.SAFETY_MAX_SLEEP_MINUTES)
                    return min(dt, cap)
            except ValueError:
                pass
        return now + timedelta(minutes=min(config.CYCLE_INTERVAL_MINUTES, config.SAFETY_MAX_SLEEP_MINUTES))

    def sleep_seconds_until(self, target: datetime, now: datetime | None = None) -> float:
        now = now or datetime.now(MSK)
        if now.tzinfo is None:
            now = now.replace(tzinfo=MSK)
        else:
            now = now.astimezone(MSK)
        if target.tzinfo is None:
            target = target.replace(tzinfo=MSK)
        return max(1.0, (target - now).total_seconds())
