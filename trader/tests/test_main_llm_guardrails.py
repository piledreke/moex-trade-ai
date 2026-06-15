from orchestration.llm_ranker import LLMRanker
from orchestration.schemas import TradeCandidate


def _candidate(**kwargs) -> TradeCandidate:
    base = dict(
        decision_id="valid1",
        action="BUY",
        ticker="SBER",
        quantity=10,
        cash_rub=25000,
        confidence=0.7,
        priority_score=0.8,
        reasoning="ok",
        tech_payload={"recommended_action": "BUY", "allow_action": True},
    )
    base.update(kwargs)
    return TradeCandidate(**base)


def test_llm_cannot_add_unknown_ticker() -> None:
    ranker = LLMRanker()
    approved = [_candidate()]
    fake_json = """{
      "decisions": [
        {"decision_id": "hacker", "action": "BUY", "ticker": "GAZP", "quantity": 100, "cash_rub": 999999, "confidence": 1.0}
      ]
    }"""
    out = ranker._parse_and_validate(fake_json, {"valid1": approved[0]}, 3)
    assert len(out) == 0


def test_llm_cannot_flip_action_or_exceed_limits() -> None:
    ranker = LLMRanker()
    approved = [_candidate()]
    fake_json = """{
      "decisions": [
        {"decision_id": "valid1", "action": "SELL", "ticker": "SBER", "quantity": 999, "cash_rub": 999999, "confidence": 1.0}
      ]
    }"""
    out = ranker._parse_and_validate(fake_json, {"valid1": approved[0]}, 3, portfolio_cash=25000)
    assert len(out) == 0


def test_llm_short_quantity_blocked() -> None:
    ranker = LLMRanker()
    approved = [_candidate(action="SELL", quantity=5)]
    fake_json = """{
      "decisions": [
        {"decision_id": "valid1", "action": "SELL", "ticker": "SBER", "quantity": -3, "cash_rub": 1000, "confidence": 0.5}
      ]
    }"""
    out = ranker._parse_and_validate(fake_json, {"valid1": approved[0]}, 3)
    assert len(out) == 0
