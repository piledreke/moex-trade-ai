#!/usr/bin/env python3
"""Smoke: short stop loss."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from risk.position_exit_rules import evaluate_position_exit


def main() -> int:
    config.AGGRESSIVE_DETERMINISTIC_EXITS = True  # type: ignore[misc]
    pos = {"quantity": 50, "avg_price": 100.0, "direction": "S"}
    r = evaluate_position_exit(pos, secid="SBER", price=101.0)
    assert r and r.suggested_action == "COVER", r
    print("OK: short stop at +1% adverse")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
