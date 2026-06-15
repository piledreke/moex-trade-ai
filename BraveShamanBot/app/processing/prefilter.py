"""Cheap gate before invoking the costly composite LLM."""
from __future__ import annotations

from app.processing.filter import FinancialPostFilter, FilterDecision


def composite_budget_prefilter(filt: FinancialPostFilter, text: str | None, has_media: bool) -> FilterDecision:
    """Reuse ``FinancialPostFilter.heuristic`` only (no auxiliary LLM call).

    - Strong keeps / drops stay as-is.
    - Weak ``no_signal`` plus media/text edge cases bubble up as *candidate* —
      composite LLM decides definitively.
    """

    return filt.heuristic(text, has_media=has_media)


def composite_should_skip(decision: FilterDecision) -> bool:
    """Return True if мы не шлём composite (очевидный мусор / пусто)."""

    if decision.is_financial:
        return False
    return decision.reason in {"spam_only", "empty", "too_short", "ticker_in_spammy_short"}
