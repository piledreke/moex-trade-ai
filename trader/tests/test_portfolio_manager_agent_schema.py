"""Tests for PortfolioManagerAgent schema validation."""

import config
from agents.schemas import PortfolioAgentDecision, TradeIntent
from agents.validators import validate_portfolio_decision


def test_max_trades_per_cycle():
    intents = [
        TradeIntent(
            intent_id=f"id{i}",
            secid="SBER",
            action="BUY",
            cash_rub=100_000,
            priority="HIGH",
            reasoning="r",
        )
        for i in range(5)
    ]
    decision = PortfolioAgentDecision(decisions=intents, portfolio_comment="")
    validated, status, _ = validate_portfolio_decision(
        decision,
        universe={"SBER", "GAZP"},
        max_trades=3,
        risk_envelope={
            "max_single_order_cash_rub": 120_000,
            "min_order_cash_rub": 100_000,
        },
        positions={},
    )
    assert len(validated.decisions) <= 3
    assert status in ("approved", "adjusted")


def test_ticker_outside_universe_skipped():
    decision = PortfolioAgentDecision(
        decisions=[
            TradeIntent(
                intent_id="x",
                secid="FAKE",
                action="BUY",
                cash_rub=100_000,
                reasoning="",
            )
        ],
        portfolio_comment="",
    )
    validated, _, _ = validate_portfolio_decision(
        decision,
        universe={"SBER"},
        max_trades=3,
        risk_envelope={
            "max_single_order_cash_rub": 120_000,
            "min_order_cash_rub": 100_000,
        },
        positions={},
    )
    assert len(validated.decisions) == 0
    assert any(s.get("reason") == "outside universe" for s in validated.skipped_opportunities)


def test_size_clamped_to_envelope():
    decision = PortfolioAgentDecision(
        decisions=[
            TradeIntent(
                intent_id="x",
                secid="SBER",
                action="BUY",
                cash_rub=100_000,
                reasoning="",
            )
        ],
        portfolio_comment="",
    )
    validated, status, _ = validate_portfolio_decision(
        decision,
        universe={"SBER"},
        max_trades=3,
        risk_envelope={
            "max_single_order_cash_rub": 120_000,
            "min_order_cash_rub": 100_000,
        },
        positions={},
    )
    assert validated.decisions[0].cash_rub == 100_000
    assert status == "approved"
