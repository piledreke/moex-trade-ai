import config
from agents.schemas import TickerAgentDecision, ValidatedTradeDecision
from memory.checkpoint import AgentCheckpoint, phase_from_action
from storage.ledger import Ledger


def test_checkpoint_table_and_phase(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(config, "ENABLE_AGENT_STATE_CHECKPOINT", True)
    Ledger(str(tmp_path / "t.db"))

    cp = AgentCheckpoint()
    assert phase_from_action("WATCH", traded=False) == "FLAT"
    assert phase_from_action("BUY", traded=True) == "TREND_LONG"

    cp.upsert_from_decision(
        TickerAgentDecision(secid="SBER", action="WATCH", thesis="plan"),
        traded=False,
    )
    row = cp.get("SBER")
    assert row is not None
    assert row["current_phase"] == "FLAT"

    cp.record_fill(
        ValidatedTradeDecision(
            intent_id="x",
            secid="SBER",
            action="BUY",
            intent_action="BUY",
            cash_rub=100_000,
        ),
    )
    row2 = cp.get("SBER")
    assert row2["current_phase"] == "TREND_LONG"
