import config
from orchestration.portfolio_rotation import PortfolioRotationEngine
from orchestration.schemas import ExitCandidate, TradeCandidate


def test_rotation_blocked_when_gap_small(monkeypatch):
    monkeypatch.setattr(config, "MIN_ROTATION_SCORE_GAP", 50.0)
    engine = PortfolioRotationEngine()
    weak = ExitCandidate(
        ticker="VTBR",
        quantity=10,
        priority_score=0.3,
        recommended_action="EXIT_POSITION",
        tech_payload={"technical_score": 40},
        news_payload={"signal": "NEGATIVE"},
    )
    strong = TradeCandidate(
        decision_id=TradeCandidate.new_id(),
        action="BUY",
        ticker="SBER",
        quantity=0,
        cash_rub=25_000,
        confidence=0.8,
        priority_score=0.9,
        reasoning="test",
        tech_payload={
            "recommended_action": "BUY",
            "allow_action": True,
            "technical_score": 80,
        },
    )
    plan = engine.build_rotation_plan(
        [weak],
        [strong],
        {"cash_rub": 500_000, "equity_rub": 1_000_000},
        {"VTBR": {"quantity": 100, "avg_price": 90}},
        {"VTBR": 89.0, "SBER": 250.0},
    )
    assert plan == []


def test_rotation_allowed_when_gap_large(monkeypatch):
    monkeypatch.setattr(config, "MIN_ROTATION_SCORE_GAP", 5.0)
    engine = PortfolioRotationEngine()
    weak = ExitCandidate(
        ticker="VTBR",
        quantity=10,
        priority_score=0.2,
        recommended_action="EXIT_POSITION",
        tech_payload={"technical_score": 35, "confidence": 0.6},
        news_payload={"signal": "STRONG_NEGATIVE", "confidence": 0.8, "weighted_sentiment": -0.5},
    )
    strong = TradeCandidate(
        decision_id=TradeCandidate.new_id(),
        action="BUY",
        ticker="SBER",
        quantity=0,
        cash_rub=25_000,
        confidence=0.85,
        priority_score=0.95,
        reasoning="test",
        news_payload={"signal": "STRONG_POSITIVE", "confidence": 0.9, "weighted_sentiment": 0.7},
        tech_payload={
            "recommended_action": "BUY",
            "allow_action": True,
            "technical_score": 85,
            "confidence": 0.8,
        },
    )
    plan = engine.build_rotation_plan(
        [weak],
        [strong],
        {"cash_rub": 500_000, "equity_rub": 1_000_000},
        {"VTBR": {"quantity": 100, "avg_price": 90}},
        {"VTBR": 89.0, "SBER": 250.0},
    )
    assert len(plan) == 2
    assert plan[0].action == "SELL"
    assert plan[1].action == "BUY"
