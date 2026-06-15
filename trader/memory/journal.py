"""Agent short/long-term memory for dossier context."""

from __future__ import annotations

import config
from agents.contracts import AgentMemoryCompact
from agents.schemas import TickerAgentDecision
from storage.agent_tables import AgentTables


class AgentJournal:
    def __init__(self, tables: AgentTables | None = None):
        self.tables = tables or AgentTables()

    def record_ticker_decision(
        self,
        decision: TickerAgentDecision,
        *,
        cycle_id: str | None = None,
    ) -> None:
        if not config.ENABLE_AGENT_JOURNAL:
            return
        summary = f"{decision.secid} {decision.action}: {decision.thesis[:120]}"
        self.tables.write_short_term_memory(
            secid=decision.secid,
            agent_name="ticker_analyst",
            event_type="decision",
            summary=summary,
            payload={"cycle_id": cycle_id, "action": decision.action},
        )

    def record_position_outcome(
        self,
        secid: str,
        *,
        pnl_pct: float,
        side: str,
        reason: str = "",
    ) -> None:
        if not config.ENABLE_AGENT_JOURNAL:
            return
        outcome = "profit" if pnl_pct > 0 else "loss" if pnl_pct < 0 else "flat"
        lesson = f"{side} {secid} closed {outcome} ({pnl_pct:.2%}) {reason}".strip()
        self.tables.write_long_term_memory(
            secid=secid,
            lesson=lesson,
            evidence={"pnl_pct": pnl_pct, "side": side},
            created_by_agent="system",
        )

    def read_compact(self, secid: str) -> AgentMemoryCompact | None:
        if not config.ENABLE_AGENT_JOURNAL:
            return None
        raw = self.tables.read_memory_compact(secid)
        return AgentMemoryCompact(
            recent_decisions=raw.get("recent_decisions", []),
            ticker_lessons=raw.get("ticker_lessons", []),
            market_lessons=raw.get("market_lessons", []),
        )

    def compact_if_needed(self, secid: str) -> None:
        """Cap short-term rows per secid (simple delete-old via SQL)."""
        if not config.ENABLE_AGENT_JOURNAL:
            return
        max_rows = config.JOURNAL_SHORT_TERM_MAX_PER_SECID
        with self.tables._connect() as conn:
            conn.execute(
                """
                DELETE FROM agent_short_term_memory
                WHERE id NOT IN (
                    SELECT id FROM agent_short_term_memory
                    WHERE secid=? OR (? IS NULL AND secid IS NULL)
                    ORDER BY id DESC LIMIT ?
                ) AND (secid=? OR (? IS NULL AND secid IS NULL))
                """,
                (secid.upper(), secid.upper(), max_rows, secid.upper(), secid.upper()),
            )
