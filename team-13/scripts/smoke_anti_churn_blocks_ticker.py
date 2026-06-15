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
    config.COMMISSION_ANTI_CHURN_TRADES_PER_HOUR = 3
    with tempfile.TemporaryDirectory() as tmp:
        tracker = CommissionTracker(Ledger(str(Path(tmp) / "c.sqlite3")))
        for _ in range(4):
            tracker.record_order_commission("SBER", "BUY", 100_000, net_pnl_rub=-50)
        tracker.update_churn_block("SBER")
        g = CommissionGuard(tracker)
        block = g.check_entry(
            "SBER",
            "BUY",
            {"equity_rub": 1_000_000},
            thesis_payload={
                "expected_target_move_pct": 0.5,
                "expected_stop_loss_pct": 0.4,
                "win_probability": 0.7,
            },
        )
        assert block is not None, block
        print("OK: anti-churn block", block.reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
