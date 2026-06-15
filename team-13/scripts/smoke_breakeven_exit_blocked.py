#!/usr/bin/env python3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from risk import trading_economics as te


def main() -> int:
    assert not te.is_take_profit_allowed(0.08)
    assert not te.is_trailing_allowed(0.08)
    assert te.is_trailing_allowed(te.trailing_activate_pct() + 0.01)
    print("OK: breakeven/take-profit/trailing thresholds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
