#!/usr/bin/env python3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agents.schemas import TickerAgentDecision
from agents.validators import validate_ticker_decision


def main() -> int:
    d = TickerAgentDecision(
        secid="SBER",
        action="BUY",
        desired_cash_rub=100_000,
        thesis="no target",
    )
    v, status, _ = validate_ticker_decision(
        d,
        has_position=False,
        position_qty=0,
        has_long=False,
        has_short=False,
        data_quality_ok=True,
        max_single_order_cash=200_000,
        max_additional_position_cash=200_000,
    )
    assert v.action == "WATCH"
    assert status == "fallback"
    print("OK: missing target rejected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
