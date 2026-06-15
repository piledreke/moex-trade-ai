import config
from orchestration.portfolio_rotation import PortfolioRotationEngine
from orchestration.schemas import ExitCandidate, TradeCandidate


def test_rotation_short_weak_cover_to_strong_short(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_SHORT_TRADING", True)
    monkeypatch.setattr(config, "MIN_ROTATION_SCORE_GAP", 5.0)
    engine = PortfolioRotationEngine()
    weak = ExitCandidate(
        ticker="SBER",
        quantity=50,
        priority_score=0.2,
        recommended_action="COVER_SHORT",
        tech_payload={"technical_score": 40, "confidence": 0.6},
        news_payload={
            "signal": "POSITIVE",
            "confidence": 0.45,
            "weighted_sentiment": 0.35,
        },
    )
    strong_short = TradeCandidate(
        decision_id=TradeCandidate.new_id(),
        action="SELL",
        ticker="VTBR",
        quantity=0,
        cash_rub=config.MIN_ORDER_CASH_RUB,
        confidence=0.85,
        priority_score=0.95,
        reasoning="bearish short",
        news_payload={
            "signal": "STRONG_NEGATIVE",
            "confidence": 0.95,
            "weighted_sentiment": -0.9,
        },
        tech_payload={
            "intent_action": "SHORT",
            "allow_action": True,
            "technical_score": 42,
            "confidence": 0.8,
        },
    )
    plan = engine.build_rotation_plan(
        [weak],
        [],
        {"cash_rub": 2_000_000},
        {"SBER": {"quantity": 100, "avg_price": 250, "direction": "S"}},
        {"SBER": 265.0, "VTBR": 0.01},
        sell_candidates=[strong_short],
    )
    assert len(plan) == 2
    assert plan[0].action == "BUY"
    assert plan[0].ticker == "SBER"
    assert plan[0].tech_payload.get("intent_action") == "COVER"
    assert plan[1].action == "SELL"
    assert plan[1].ticker == "VTBR"
