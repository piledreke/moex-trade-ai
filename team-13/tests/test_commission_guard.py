import config
from risk.commission_guard import CommissionGuard
from storage.commission_tracker import CommissionTracker
from storage.ledger import Ledger


def test_scalp_rejected(tmp_path):
    g = CommissionGuard(CommissionTracker(Ledger(str(tmp_path / "t.sqlite3"))))
    block = g.check_entry(
        "SBER",
        "BUY",
        {"equity_rub": 1_000_000},
        thesis_payload={
            "expected_target_move_pct": 0.1,
            "expected_stop_loss_pct": 0.4,
            "win_probability": 0.6,
        },
    )
    assert block is not None
    assert "target" in block.reason.lower() or "commission" in block.reason.lower()


def test_valid_entry_passes(tmp_path):
    g = CommissionGuard(CommissionTracker(Ledger(str(tmp_path / "t2.sqlite3"))))
    block = g.check_entry(
        "SBER",
        "BUY",
        {"equity_rub": 1_000_000},
        thesis_payload={
            "expected_target_move_pct": 0.5,
            "expected_stop_loss_pct": 0.4,
            "win_probability": 0.65,
        },
    )
    assert block is None
