#!/usr/bin/env python3
"""Smoke: STRONG_BULL blocks short."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.schemas import TickerAgentDecision
from agents.validators import validate_ticker_decision


def main() -> int:
    td = TickerAgentDecision(
        secid="SBER", action="SHORT", desired_cash_rub=100_000, thesis="test"
    )
    out, status, _ = validate_ticker_decision(
        td,
        has_position=False,
        position_qty=0,
        has_long=False,
        has_short=False,
        data_quality_ok=True,
        max_single_order_cash=150_000,
        max_additional_position_cash=500_000,
        allow_shorts=True,
        regime_label="STRONG_BULL",
    )
    assert out.action == "WATCH" and status == "fallback", (out, status)
    print("OK: STRONG_BULL blocks short")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
