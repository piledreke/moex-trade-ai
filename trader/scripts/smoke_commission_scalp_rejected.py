#!/usr/bin/env python3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from risk.commission_guard import CommissionGuard


def main() -> int:
    g = CommissionGuard()
    r = g.check_entry(
        "SBER",
        "BUY",
        {"equity_rub": 1_000_000},
        thesis_payload={
            "expected_target_move_pct": 0.1,
            "expected_stop_loss_pct": 0.4,
            "win_probability": 0.6,
        },
    )
    assert r is not None, r
    print("OK: scalp rejected", r.reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
