"""On-demand alert replan when force_entry was ignored by PM."""

from __future__ import annotations

import config
from agents.schemas import PortfolioAgentDecision, TickerAgentDecision
from entry.price_defer_tracker import PriceDeferTracker
from logger_setup import log


def request_replan_for_ignored_force(
    ticker_decisions: list[TickerAgentDecision],
    portfolio_decision: PortfolioAgentDecision,
) -> None:
    if not config.ENABLE_ALERT_PLANNER:
        return
    pm_secids = {
        i.secid.upper()
        for i in portfolio_decision.decisions
        if i.action in ("BUY", "ADD", "SHORT", "ADD_SHORT")
    }
    tracker = PriceDeferTracker()
    for decision in ticker_decisions:
        secid = decision.secid.upper()
        ctx = tracker.build_context(secid)
        if not ctx.force_entry_required:
            continue
        if decision.action not in ("WATCH", "HOLD"):
            continue
        if secid in pm_secids:
            continue
        if decision.preferred_entry_price is None:
            continue
        try:
            from alerting.store import AlertStore

            AlertStore().request_replan_secid(secid)
            log.info(f"force_entry_replan requested for {secid}")
        except Exception as e:
            log.warning(f"force_entry_replan failed {secid}: {e}")
