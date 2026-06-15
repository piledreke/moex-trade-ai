#!/usr/bin/env python3
"""Smoke: trade budget allows high daily count (simulated)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from risk.trade_budget import TradeBudget


def main() -> int:
    budget = TradeBudget(arena_trades_today=100, ledger=None)
    ok, _ = budget.can_open_new_position(high_confidence=True)
    assert ok, "soft limit should allow high-conf at 100 trades"
    assert budget.remaining_hard > 0
    print(f"OK: remaining_hard={budget.remaining_hard} soft={budget.remaining_soft}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
