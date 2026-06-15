#!/usr/bin/env python3
"""Simulate commission load invariants for active day."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
from storage.commission_tracker import CommissionTracker
from storage.ledger import Ledger


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tracker = CommissionTracker(Ledger(str(Path(tmp) / "d.sqlite3")))
        equity = 1_000_000
        for i in range(100):
            tracker.record_order_commission(f"T{i%10}", "BUY", 100_000, net_pnl_rub=50)
        spent = tracker.daily_commission_fraction(equity)
        assert spent < config.DAILY_COMMISSION_BUDGET_PCT + 0.02
        print(f"OK: 100 trades commission {spent*100:.2f}% of capital")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
