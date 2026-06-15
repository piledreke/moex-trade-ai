"""Deterministic cash deployment when portfolio cash exceeds reserve."""

from __future__ import annotations

import uuid

import config
from agents.schemas import (
    MarketSessionDossier,
    PortfolioAgentDecision,
    TickerAgentDecision,
    TradeIntent,
)
from logger_setup import log
from portfolio_state import is_long_position, is_short_position
from risk.aggressive_guard import AggressiveGuard


def idle_cash_pct(portfolio_state: dict) -> float:
    equity = float(portfolio_state.get("equity_rub") or 0)
    cash = float(portfolio_state.get("cash_rub") or 0)
    if equity <= 0:
        return 0.0
    return cash / equity


def cash_deploy_threshold_pct() -> float:
    return config.MIN_CASH_PCT + config.CASH_DEPLOY_BUFFER


def should_deploy_cash(portfolio_state: dict, risk_envelope: dict) -> bool:
    if not config.ENABLE_CASH_DEPLOYMENT:
        return False
    if config.KILL_SWITCH or AggressiveGuard().is_auto_kill_switch():
        return False
    if not portfolio_state.get("_allow_buys", True):
        return False
    if not risk_envelope.get("entry_window_ok", True):
        return False
    return idle_cash_pct(portfolio_state) > cash_deploy_threshold_pct()


def _force_entry_secids(ticker_decisions: list[TickerAgentDecision]) -> set[str]:
    from entry.price_defer_tracker import PriceDeferTracker

    out: set[str] = set()
    tracker = PriceDeferTracker()
    for d in ticker_decisions:
        ctx = tracker.build_context(d.secid)
        if ctx.force_entry_required:
            out.add(d.secid.upper())
    return out


def enrich_portfolio_with_cash_deployment(
    portfolio_decision: PortfolioAgentDecision,
    session: MarketSessionDossier,
    ticker_decisions: list[TickerAgentDecision],
) -> PortfolioAgentDecision:
    """Append PROBE BUY intents for liquid tickers when cash is idle."""
    ps = session.portfolio_state
    risk = session.risk_envelope
    if not should_deploy_cash(ps, risk):
        return portfolio_decision

    has_buy = any(
        i.action in ("BUY", "ADD", "SHORT", "ADD_SHORT")
        for i in portfolio_decision.decisions
    )
    if has_buy:
        return portfolio_decision

    positions = ps.get("positions", {})
    force_secids = _force_entry_secids(ticker_decisions)
    probe_cash = float(
        risk.get("default_probe_order_cash_rub")
        or config.DEFAULT_PROBE_ORDER_CASH_RUB
    )
    min_cash = float(risk.get("min_order_cash_rub") or config.MIN_ORDER_CASH_RUB)
    cash_rub = max(probe_cash, min_cash)

    added: list[TradeIntent] = []
    for secid in config.CASH_DEPLOY_UNIVERSE:
        if secid in force_secids:
            continue
        pos = positions.get(secid, {})
        if is_long_position(pos) or is_short_position(pos):
            continue
        if int(pos.get("quantity", 0) or 0) > 0:
            continue
        if not risk.get("allow_shorts", False):
            pass
        added.append(
            TradeIntent(
                intent_id=uuid.uuid4().hex[:16],
                secid=secid,
                action="BUY",
                cash_rub=cash_rub,
                priority="HIGH",
                reasoning="cash_deployment_pass",
                source_agent_thesis="Idle cash above reserve — deterministic PROBE deploy",
            )
        )
        if len(added) >= 3:
            break

    if not added:
        return portfolio_decision

    log.info(
        f"cash_deployment_pass: adding {len(added)} PROBE intent(s) "
        f"(idle_cash_pct={idle_cash_pct(ps):.2%})"
    )
    portfolio_decision.decisions.extend(added)
    portfolio_decision.portfolio_comment = (
        f"{portfolio_decision.portfolio_comment} | "
        f"cash_deployment_pass: {len(added)} PROBE BUY"
    ).strip(" |")
    return portfolio_decision
