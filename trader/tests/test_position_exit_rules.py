import config
from risk.position_exit_rules import evaluate_position_exit


def test_stop_loss_long(monkeypatch):
    monkeypatch.setattr(config, "AGGRESSIVE_DETERMINISTIC_EXITS", True)
    monkeypatch.setattr(config, "STOP_LOSS_PCT_MAX_LONG", 0.9)
    pos = {"quantity": 100, "avg_price": 100.0, "direction": "B"}
    r = evaluate_position_exit(pos, secid="SBER", price=98.0)
    assert r is not None
    assert r.suggested_action == "EXIT"


def test_trailing_trim(monkeypatch):
    monkeypatch.setattr(config, "AGGRESSIVE_DETERMINISTIC_EXITS", True)
    monkeypatch.setattr(config, "EXIT_TRIM_ON_FLOW_REVERSAL_PNL_PCT", 0.6)
    pos = {"quantity": 50, "avg_price": 100.0, "direction": "B"}
    r = evaluate_position_exit(
        pos, secid="SBER", price=100.7, flow_reversing=True
    )
    assert r is not None
    assert r.suggested_action == "TRIM"
    assert r.quantity_pct == 50.0
