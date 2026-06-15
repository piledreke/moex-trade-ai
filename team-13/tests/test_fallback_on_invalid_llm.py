from unittest.mock import MagicMock

import config
from orchestration.llm_ranker import LLMRanker
from orchestration.schemas import TradeCandidate


class _GarbagePolza:
    def chat(self, messages, **kwargs):
        return "not json at all {{{"


def test_fallback_on_invalid_llm(monkeypatch) -> None:
    monkeypatch.setattr(config, "ENABLE_LLM", True)
    monkeypatch.setattr(config, "POLZA_API_KEY", "test-key")
    ranker = LLMRanker(polza=_GarbagePolza(), ledger=MagicMock())
    approved = [
        TradeCandidate(
            decision_id="a1",
            action="BUY",
            ticker="SBER",
            quantity=5,
            cash_rub=10000,
            confidence=0.6,
            priority_score=0.9,
            reasoning="high",
            tech_payload={},
        ),
        TradeCandidate(
            decision_id="a2",
            action="BUY",
            ticker="GAZP",
            quantity=5,
            cash_rub=10000,
            confidence=0.5,
            priority_score=0.4,
            reasoning="low",
            tech_payload={},
        ),
    ]
    out = ranker.rank(approved, {"cash_rub": 50000, "positions": {}}, max_trades=1)
    assert len(out) == 1
    assert out[0].ticker == "SBER"
