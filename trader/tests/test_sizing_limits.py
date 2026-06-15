"""Order sizing: MIN_ORDER 100k, pct-only max cap."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

import config
from agents.ticker_dossier import compute_risk_envelope
from orchestration.schemas import TradeCandidate
from risk.risk_governor import RiskGovernor
from risk.trade_budget import TradeBudget


def test_compute_risk_envelope_pct_only_allows_100k_min(monkeypatch):
    monkeypatch.setattr(config, "MAX_SINGLE_ORDER_CASH_RUB", 0)
    monkeypatch.setattr(config, "MAX_SINGLE_ORDER_PCT", 0.12)
    monkeypatch.setattr(config, "MIN_ORDER_CASH_RUB", 100_000)
    monkeypatch.setattr(config, "MIN_CASH_PCT", 0.03)
    env = compute_risk_envelope(
        {"equity_rub": 1_000_000, "cash_rub": 900_000, "positions": {}}
    )
    assert env["max_single_order_cash_rub"] >= 100_000
    assert env["min_order_cash_rub"] == 100_000


def test_risk_governor_buy_at_min_order(monkeypatch):
    monkeypatch.setattr(config, "MARKET_SCHEDULE_ENABLED", False)
    monkeypatch.setattr(config, "MIN_ORDER_CASH_RUB", 100_000)
    monkeypatch.setattr(config, "MAX_SINGLE_ORDER_PCT", 0.12)
    gov = RiskGovernor(TradeBudget(0))
    equity = 2_000_000
    c = TradeCandidate(
        decision_id="x",
        action="BUY",
        ticker="SBER",
        quantity=0,
        cash_rub=100_000,
        confidence=0.8,
        priority_score=0.8,
        reasoning="",
        tech_payload={
            "recommended_action": "BUY",
            "allow_action": True,
            "expected_target_move_pct": 0.5,
            "expected_stop_loss_pct": 0.4,
            "win_probability": 0.65,
        },
    )
    r = gov.evaluate_buy(
        c,
        {
            "cash_rub": equity,
            "equity_rub": equity,
            "positions_value_rub": 0,
            "positions": {},
            "prices": {"SBER": 250.0},
        },
    )
    assert r.allowed
    assert r.adjusted_cash_rub >= 100_000


def test_settings_reject_min_above_pct_cap(monkeypatch):
    from config import Settings

    with pytest.raises(ValidationError, match="MIN_ORDER_CASH_RUB"):
        Settings(
            MIN_ORDER_CASH_RUB=200_000,
            INITIAL_CAPITAL_RUB=1_000_000,
            MAX_SINGLE_ORDER_PCT=0.12,
            MAX_SINGLE_ORDER_CASH_RUB=0,
        )
