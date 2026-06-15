"""Risk governor GigaPack veto tests."""

from __future__ import annotations

import config
from orchestration.schemas import TradeCandidate
from risk.risk_governor import RiskGovernor


def test_giga_momentum_bottom_veto(monkeypatch) -> None:
    monkeypatch.setattr(config, "ENABLE_GIGA_MOMENTUM_VETO", True)
    monkeypatch.setattr(config, "GIGA_MOMENTUM_VETO_BOTTOM_PCT", 0.20)
    gov = RiskGovernor()
    candidate = TradeCandidate(
        decision_id="t1",
        action="BUY",
        ticker="SBER",
        quantity=10,
        cash_rub=25_000,
        confidence=0.8,
        priority_score=0.8,
        reasoning="test",
        tech_payload={
            "allow_action": True,
            "recommended_action": "BUY",
            "expected_target_move_pct": 0.5,
            "expected_stop_loss_pct": 0.4,
            "win_probability": 0.65,
        },
    )
    portfolio = {
        "cash_rub": 500_000,
        "equity_rub": 1_000_000,
        "positions": {},
        "prices": {"SBER": 250.0},
        "_giga_momentum": {
            "SBER": {"total_rank_percentile": 0.10, "spread_bbo_q80": 5.0},
        },
    }
    result = gov.evaluate_buy(candidate, portfolio)
    assert result.allowed is False
    assert "Giga momentum" in result.reason


def test_giga_spread_q80_veto(monkeypatch) -> None:
    monkeypatch.setattr(config, "ENABLE_GIGA_MOMENTUM_VETO", False)
    monkeypatch.setattr(config, "GIGA_SPREAD_Q80_MAX", 10.0)
    gov = RiskGovernor()
    candidate = TradeCandidate(
        decision_id="t2",
        action="BUY",
        ticker="GAZP",
        quantity=10,
        cash_rub=25_000,
        confidence=0.8,
        priority_score=0.8,
        reasoning="test",
        tech_payload={
            "allow_action": True,
            "recommended_action": "BUY",
            "expected_target_move_pct": 0.5,
            "expected_stop_loss_pct": 0.4,
            "win_probability": 0.65,
        },
    )
    portfolio = {
        "cash_rub": 500_000,
        "equity_rub": 1_000_000,
        "positions": {},
        "prices": {"GAZP": 150.0},
        "_giga_momentum": {
            "GAZP": {"spread_bbo_q80": 12.5},
        },
    }
    result = gov.evaluate_buy(candidate, portfolio)
    assert result.allowed is False
    assert "spread q80" in result.reason
