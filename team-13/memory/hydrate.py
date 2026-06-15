"""Assemble consolidated memory for dossier / LLM semi-static context."""

from __future__ import annotations

from typing import Any

import config
from entry.price_defer_tracker import PriceDeferTracker
from memory.checkpoint import AgentCheckpoint
from memory.journal import AgentJournal
from storage.ledger import Ledger


def build_hydrated_context(secid: str, *, sticky: dict | None = None) -> dict[str, Any]:
    """Hydrate per-ticker state from SQLite for dossier and prompt layering."""
    secid = secid.upper()
    ctx: dict[str, Any] = {
        "secid": secid,
        "active_phase": "FLAT",
        "checkpoint": None,
        "sticky_thesis": sticky,
        "agent_memory": None,
        "entry_defer": None,
        "long_term_lessons": [],
    }

    if config.ENABLE_AGENT_STATE_CHECKPOINT:
        row = AgentCheckpoint().get(secid)
        if row:
            ctx["checkpoint"] = dict(row)
            ctx["active_phase"] = row.get("current_phase") or "FLAT"

    if sticky is None and config.LEDGER_DB_PATH:
        raw = Ledger(config.LEDGER_DB_PATH).get_sticky_thesis(secid)
        if raw:
            ctx["sticky_thesis"] = raw

    if config.ENABLE_AGENT_JOURNAL:
        mem = AgentJournal().read_compact(secid)
        if mem:
            ctx["agent_memory"] = mem.model_dump(mode="json")

    defer = PriceDeferTracker().build_context(secid, sticky=sticky)
    ctx["entry_defer"] = defer.model_dump(mode="json")

    if config.ENABLE_AGENT_JOURNAL:
        from storage.agent_tables import AgentTables

        compact = AgentTables().read_memory_compact(secid)
        ctx["long_term_lessons"] = compact.get("ticker_lessons", [])[:5]

    return ctx
