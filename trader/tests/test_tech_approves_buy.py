"""Aggressive entry gate for tech-only mode."""

import config
from orchestration.decision_engine import tech_approves_buy


def test_tech_approves_buy_strict_buy():
    assert tech_approves_buy(
        {
            "recommended_action": "BUY",
            "allow_action": True,
            "confidence": 0.6,
            "technical_score": 70,
        }
    )


def test_tech_approves_buy_aggressive_wait(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_TECHNICAL_ONLY_BUYS", True)
    monkeypatch.setattr(config, "MIN_BUY_SCORE_FOR_TECH_ONLY", 58)
    monkeypatch.setattr(config, "MIN_TECH_CONFIDENCE", 0.42)
    assert tech_approves_buy(
        {
            "recommended_action": "WAIT",
            "allow_action": False,
            "confidence": 0.5,
            "technical_score": 62,
        }
    )


def test_tech_approves_buy_rejects_low_score_wait(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_TECHNICAL_ONLY_BUYS", True)
    monkeypatch.setattr(config, "MIN_BUY_SCORE_FOR_TECH_ONLY", 58)
    assert not tech_approves_buy(
        {
            "recommended_action": "WAIT",
            "allow_action": False,
            "confidence": 0.5,
            "technical_score": 40,
        }
    )
