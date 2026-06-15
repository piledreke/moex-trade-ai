"""Time-based conviction decay for agent theses."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta

import config
from storage.agent_tables import AgentTables

MSK = timezone(timedelta(hours=3))


class ConvictionDecay:
    def __init__(self, tables: AgentTables | None = None):
        self.tables = tables or AgentTables()

    def decayed_confidence(
        self,
        initial: float,
        created_at_iso: str,
        valid_until_iso: str,
    ) -> float:
        try:
            created = datetime.fromisoformat(created_at_iso)
            valid_until = datetime.fromisoformat(valid_until_iso)
            if created.tzinfo is None:
                created = created.replace(tzinfo=MSK)
            if valid_until.tzinfo is None:
                valid_until = valid_until.replace(tzinfo=MSK)
        except ValueError:
            return initial
        now = datetime.now(MSK)
        total = max(1.0, (valid_until - created).total_seconds())
        elapsed = max(0.0, (now - created).total_seconds())
        ratio = min(1.0, elapsed / total)
        # mild exponential: retain at least 20% of initial at expiry
        return max(0.0, initial * (1.0 - 0.8 * ratio))

    def run_tick(self) -> list[str]:
        """Update confidences; return secids needing RECHECK wake."""
        if not config.ENABLE_CONVICTION_DECAY:
            return []
        recheck: list[str] = []
        for row in self.tables.list_active_theses():
            conf = self.decayed_confidence(
                float(row["confidence_initial"]),
                row["created_at"],
                row["valid_until"],
            )
            self.tables.update_thesis_confidence(row["thesis_id"], conf)
            if conf < config.THESIS_DECAY_REVIEW_THRESHOLD:
                recheck.append(row["secid"])
        return recheck
