#!/usr/bin/env python3
"""Smoke: short allowed when regime favors shorts."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from agents.validators import validate_portfolio_decision
from agents.schemas import PortfolioAgentDecision, TradeIntent


def main() -> int:
    d = PortfolioAgentDecision(
        decisions=[
            TradeIntent(
                intent_id="1",
                secid="SBER",
                action="SHORT",
                cash_rub=100_000,
                reasoning="bear",
            )
        ]
    )
    v, _, _ = validate_portfolio_decision(
        d,
        universe={"SBER"},
        max_trades=3,
        risk_envelope={
            "max_single_order_cash_rub": 150_000,
            "min_order_cash_rub": 100_000,
            "allow_shorts": True,
            "regime_favor_shorts": True,
            "regime_label": "BEAR",
        },
        positions={},
    )
    assert v.decisions, v
    print("OK: short in BEAR regime")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
