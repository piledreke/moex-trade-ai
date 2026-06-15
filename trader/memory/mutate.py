"""Central Mutate step after agent cycle outcomes."""

from __future__ import annotations

from typing import Iterable

import config
from agents.schemas import TickerAgentDecision, ValidatedTradeDecision
from entry.price_defer_tracker import PriceDeferTracker
from memory.checkpoint import AgentCheckpoint
from memory.consolidation import decay_and_archive
from memory.journal import AgentJournal
from storage.ledger import Ledger


def record_cycle_end(
    *,
    cycle_id: str,
    ticker_decisions: list[TickerAgentDecision],
    traded_secids: set[str],
    validated_trades: Iterable[ValidatedTradeDecision] | None = None,
    wake_payload_by_secid: dict[str, dict] | None = None,
) -> None:
    """Defer counters, checkpoints, journal compaction, memory decay."""
    ledger = Ledger(config.LEDGER_DB_PATH)
    defer = PriceDeferTracker(ledger)
    defer.record_cycle_outcomes(
        cycle_id=cycle_id,
        wake_payload_by_secid=wake_payload_by_secid or {},
        ticker_decisions=ticker_decisions,
        traded_secids=traded_secids,
    )

    checkpoint = AgentCheckpoint(ledger)
    validated_by_secid = {
        v.secid.upper(): v for v in (validated_trades or [])
    }

    for decision in ticker_decisions:
        secid = decision.secid.upper()
        traded = secid in traded_secids
        sticky = ledger.get_sticky_thesis(secid)
        checkpoint.upsert_from_decision(
            decision, traded=traded, sticky=sticky
        )
        if traded and secid in validated_by_secid:
            checkpoint.record_fill(validated_by_secid[secid])

    if config.ENABLE_AGENT_JOURNAL:
        journal = AgentJournal()
        for decision in ticker_decisions:
            journal.compact_if_needed(decision.secid)

    decay_and_archive(None)
