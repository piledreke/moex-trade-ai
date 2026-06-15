"""Post-decision hooks: thesis, schedule, journal."""

from __future__ import annotations

import json

import config
from agents.contracts import AgentThesis, InvalidationCondition, NextWakePolicy
from agents.schemas import TickerAgentDecision
from memory.journal import AgentJournal
from scheduling.agent_scheduler import AgentScheduler
from storage.agent_tables import AgentTables

_tables = AgentTables()
_scheduler = AgentScheduler(_tables)
_journal = AgentJournal(_tables)


def after_ticker_decision(
    decision: TickerAgentDecision,
    *,
    cycle_id: str | None = None,
) -> None:
    if decision.next_wake_policy and config.ENABLE_NEXT_WAKE_POLICY:
        _scheduler.persist_policy(
            decision.next_wake_policy,
            secid=decision.secid,
            source_agent="ticker_analyst",
        )
    if decision.agent_thesis and config.ENABLE_AGENT_THESES:
        _tables.save_thesis(decision.agent_thesis, decision_id=cycle_id)
    _journal.record_ticker_decision(decision, cycle_id=cycle_id)
    _journal.compact_if_needed(decision.secid)
    _maybe_request_alert_replan(decision)


def after_portfolio_decision(
    policy: NextWakePolicy | None,
    portfolio_state: dict | None = None,
) -> None:
    if policy and config.ENABLE_NEXT_WAKE_POLICY:
        _scheduler.persist_policy(policy, secid=None, source_agent="portfolio_manager")
    if portfolio_state and config.ENABLE_NEXT_WAKE_POLICY:
        _maybe_accelerate_wake_for_idle_cash(portfolio_state)


def _maybe_accelerate_wake_for_idle_cash(portfolio_state: dict) -> None:
    from orchestration.cash_deployment import idle_cash_pct

    if idle_cash_pct(portfolio_state) < config.HIGH_IDLE_CASH_PCT:
        return
    mins = max(1, config.HIGH_IDLE_CASH_WAKE_SECONDS // 60)
    accelerated = NextWakePolicy(
        mode="TIME_ONLY",
        min_sleep_minutes=mins,
        max_sleep_minutes=mins,
        urgency_hint="HIGH",
    )
    _scheduler.persist_policy(
        accelerated, secid=None, source_agent="idle_cash_accelerator"
    )


def _maybe_request_alert_replan(decision: TickerAgentDecision) -> None:
    if not config.ENABLE_ALERT_PLANNER:
        return
    if decision.action not in ("WATCH", "HOLD"):
        return
    if decision.preferred_entry_price is None or not decision.entry_side:
        return
    try:
        from alerting.store import AlertStore

        AlertStore().request_replan_secid(decision.secid)
    except Exception:
        pass


def load_active_thesis(secid: str) -> AgentThesis | None:
    if not config.ENABLE_AGENT_THESES:
        return None
    row = _tables.get_active_thesis(secid)
    if not row:
        return None
    try:
        inv = json.loads(row.get("invalidation_conditions_json") or "[]")
        conf = json.loads(row.get("confirmation_conditions_json") or "[]")
        from agents.contracts import ConfirmationCondition

        return AgentThesis(
            secid=row["secid"],
            side=row["side"],  # type: ignore[arg-type]
            narrative=row["narrative"],
            confidence=float(row["confidence_current"]),
            valid_until_minutes=90,
            invalidation_conditions=[
                InvalidationCondition.model_validate(x) for x in inv
            ],
            confirmation_conditions=[
                ConfirmationCondition.model_validate(x) for x in conf
            ],
        )
    except Exception:
        return None
