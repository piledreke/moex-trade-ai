#!/usr/bin/env python3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
from risk.commission_guard import CommissionGuard
from storage.commission_tracker import CommissionTracker
from storage.ledger import Ledger


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "b.sqlite3")
        ledger = Ledger(db)
        tracker = CommissionTracker(ledger)
        equity = 1_000_000
        budget = equity * config.DAILY_COMMISSION_BUDGET_PCT
        for _ in range(55):
            tracker.record_order_commission("SBER", "BUY", 2_000_000)
        g = CommissionGuard(tracker)
        spent = tracker.daily_commission_fraction(equity)
        assert spent >= config.DAILY_COMMISSION_BUDGET_PCT, spent
        block = g.check_entry(
            "GAZP",
            "BUY",
            {"equity_rub": equity},
            thesis_payload={
                "expected_target_move_pct": 0.5,
                "expected_stop_loss_pct": 0.4,
                "win_probability": 0.7,
            },
        )
        assert block is not None, block
        exit_ok = g.check_entry(
            "SBER",
            "EXIT",
            {"equity_rub": equity},
            thesis_payload={},
        )
        assert exit_ok is None
        print("OK: budget blocks entries, exits allowed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
