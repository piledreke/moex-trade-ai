from datetime import datetime, timedelta, timezone

import config
from risk.llm_call_budget import LLMCallBudget

MSK = timezone(timedelta(hours=3))


def test_hard_limit_blocks(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENABLE_LLM_CALL_BUDGET", True)
    monkeypatch.setattr(config, "LLM_CALL_BUDGET_HARD_LIMIT_PER_DAY", 2)
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "b.sqlite3"))
    from storage.ledger import Ledger

    Ledger(str(tmp_path / "b.sqlite3"))
    budget = LLMCallBudget()
    budget.record_call("ticker_analyst", "m")
    budget.record_call("ticker_analyst", "m")
    ok, reason = budget.can_call("ticker_analyst", "m")
    assert not ok
    assert "Daily" in reason


def test_min_confidence_rises_near_limit(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENABLE_LLM_CALL_BUDGET", True)
    monkeypatch.setattr(config, "LLM_CALL_BUDGET_PER_HOUR", 10)
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "b2.sqlite3"))
    from storage.ledger import Ledger

    Ledger(str(tmp_path / "b2.sqlite3"))
    budget = LLMCallBudget()
    for _ in range(9):
        budget.record_call("x", "m")
    assert budget.min_confidence_for_call(0.5) > 0.5
