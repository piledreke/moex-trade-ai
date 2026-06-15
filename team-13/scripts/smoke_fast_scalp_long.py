#!/usr/bin/env python3
"""Smoke: deterministic exit trim on profit reversal."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from risk.position_exit_rules import evaluate_position_exit


def main() -> int:
    config.AGGRESSIVE_DETERMINISTIC_EXITS = True  # type: ignore[misc]
    pos = {"quantity": 100, "avg_price": 100.0, "direction": "B"}
    r = evaluate_position_exit(pos, secid="SBER", price=100.8, flow_reversing=True)
    assert r and r.suggested_action == "TRIM", r
    print("OK: scalp trim at +0.8% with flow reversal")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
