"""Validation helpers for LLM agent outputs."""

from __future__ import annotations

from typing import Any

import config
from agents.schemas import (
    PortfolioAgentDecision,
    TickerAction,
    TickerAgentDecision,
    TradeIntent,
    ValidationStatus,
)
from logger_setup import log
from portfolio_state import is_long_position, is_short_position


def log_validation_error(component: str, message: str, raw: str = "") -> None:
    log.warning(f"{component} validation error: {message}")
    if raw:
        log.debug(raw[:500])


def parse_ticker_decision(data: dict[str, Any], secid: str) -> TickerAgentDecision:
    payload = dict(data)
    payload.setdefault("secid", secid.upper())
    return TickerAgentDecision.model_validate(payload)


def parse_portfolio_decision(data: dict[str, Any]) -> PortfolioAgentDecision:
    return PortfolioAgentDecision.model_validate(data)


def fallback_ticker_decision(secid: str, action: TickerAction, reason: str) -> TickerAgentDecision:
    return TickerAgentDecision(secid=secid.upper(), action=action, thesis=reason)


def validate_ticker_decision(
    decision: TickerAgentDecision,
    *,
    has_position: bool,
    position_qty: int,
    has_long: bool,
    has_short: bool,
    data_quality_ok: bool,
    max_single_order_cash: float,
    max_additional_position_cash: float,
    allow_shorts: bool = False,
    regime_label: str = "",
) -> tuple[TickerAgentDecision, ValidationStatus, str]:
    d = decision.model_copy(deep=True)
    status: ValidationStatus = "approved"

    if not data_quality_ok and d.action in ("BUY", "ADD", "SHORT", "ADD_SHORT"):
        d.action = "WATCH"
        return d, "fallback", "stale data"

    if d.action in ("SHORT", "ADD_SHORT") and not allow_shorts:
        d.action = "WATCH"
        return d, "fallback", "shorts disabled"

    if d.action in ("BUY", "ADD", "SHORT", "ADD_SHORT"):
        if not d.desired_cash_rub or d.desired_cash_rub < config.MIN_ORDER_CASH_RUB:
            d.action = "WATCH"
            return d, "fallback", "missing or sub-min cash"
        if d.desired_cash_rub > max_single_order_cash:
            d.desired_cash_rub = max_single_order_cash
            status = "adjusted"

    if d.action in ("TRIM", "EXIT") and not has_long:
        d.action = "HOLD"
        return d, "fallback", "no long to sell"

    if d.action in ("COVER", "TRIM_SHORT") and not has_short:
        d.action = "HOLD"
        return d, "fallback", "no short to cover"

    if d.action in ("TRIM", "EXIT", "COVER", "TRIM_SHORT"):
        if not d.desired_quantity or d.desired_quantity <= 0:
            d.desired_quantity = position_qty
        if d.desired_quantity <= 0:
            d.action = "HOLD"
            return d, "fallback", "missing quantity"

    return d, status, ""


def validate_portfolio_decision(
    decision: PortfolioAgentDecision,
    *,
    universe: set[str],
    max_trades: int,
    risk_envelope: dict[str, Any],
    positions: dict[str, Any],
) -> tuple[PortfolioAgentDecision, ValidationStatus, str]:
    min_order = float(risk_envelope.get("min_order_cash_rub", config.MIN_ORDER_CASH_RUB))
    max_single = float(
        risk_envelope.get("max_single_order_cash_rub", config.MAX_SINGLE_ORDER_CASH_RUB)
    )
    validated_intents: list[TradeIntent] = []
    skipped = list(decision.skipped_opportunities)
    status: ValidationStatus = "approved"

    for intent in decision.decisions:
        secid = intent.secid.upper()
        if secid not in universe:
            skipped.append({"secid": secid, "reason": "outside universe"})
            continue
        pos = positions.get(secid, {})
        if intent.action in ("BUY", "ADD", "SHORT", "ADD_SHORT"):
            cash = float(intent.cash_rub or 0)
            if cash < min_order:
                skipped.append({"secid": secid, "reason": "below min order"})
                continue
            if cash > max_single:
                intent.cash_rub = max_single
                status = "adjusted"
        validated_intents.append(intent)
        if len(validated_intents) >= max_trades:
            status = "adjusted"
            break

    out = PortfolioAgentDecision(
        decisions=validated_intents[:max_trades],
        skipped_opportunities=skipped,
        portfolio_comment=decision.portfolio_comment,
        next_wake_policy=decision.next_wake_policy,
    )
    return out, status, ""
