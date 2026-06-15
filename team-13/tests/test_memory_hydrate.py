import config
from memory.hydrate import build_hydrated_context
from storage.ledger import Ledger


def test_hydrate_includes_defer_and_sticky(tmp_path, monkeypatch):
    db = str(tmp_path / "h.db")
    monkeypatch.setattr(config, "LEDGER_DB_PATH", db)
    monkeypatch.setattr(config, "ENABLE_AGENT_STATE_CHECKPOINT", True)
    ledger = Ledger(db)
    ledger.upsert_sticky_thesis(
        "GAZP",
        cycle_id="c1",
        thesis_json={"preferred_entry_price": 150.0, "entry_side": "LONG"},
    )

    ctx = build_hydrated_context("GAZP")
    assert ctx["secid"] == "GAZP"
    assert ctx["entry_defer"] is not None
    assert ctx["entry_defer"]["max_defers"] >= 1
