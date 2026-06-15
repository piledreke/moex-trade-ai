"""LLM call rate limiting."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import config
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


class LLMCallBudget:
    def __init__(self, ledger: Ledger | None = None):
        self.ledger = ledger or Ledger()

    def _count_since(self, since_iso: str) -> int:
        rows = self.ledger.recent_llm_calls(limit=5000)
        return sum(1 for r in rows if (r.get("ts") or "") >= since_iso)

    def can_call(self, component: str, model: str) -> tuple[bool, str]:
        if not config.ENABLE_LLM_CALL_BUDGET:
            return True, "budget disabled"
        now = datetime.now(MSK)
        hour_ago = (now - timedelta(hours=1)).isoformat()
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        hourly = self._count_since(hour_ago)
        daily = self._count_since(day_start)
        if daily >= config.LLM_CALL_BUDGET_HARD_LIMIT_PER_DAY:
            return False, f"Daily LLM budget exhausted ({daily})"
        if hourly >= config.LLM_CALL_BUDGET_PER_HOUR:
            return False, f"Hourly LLM budget exhausted ({hourly})"
        return True, "ok"

    def record_call(self, component: str, model: str) -> None:
        if not config.ENABLE_LLM_CALL_BUDGET:
            return
        from prompt_framework.logging import LLMCallRecord

        rec = LLMCallRecord(
            ts=datetime.now(MSK).isoformat(),
            component=component,
            prompt_id="direct",
            prompt_version="",
            model=model or "",
            validation_status="recorded",
        )
        self.ledger.save_llm_call(rec)

    def min_confidence_for_call(self, base: float) -> float:
        if not config.ENABLE_LLM_CALL_BUDGET:
            return base
        now = datetime.now(MSK)
        hour_ago = (now - timedelta(hours=1)).isoformat()
        hourly = self._count_since(hour_ago)
        limit = max(1, config.LLM_CALL_BUDGET_PER_HOUR)
        ratio = hourly / limit
        if ratio < 0.7:
            return base
        if ratio < 0.9:
            return min(0.95, base + 0.1)
        return min(0.95, base + 0.2)
