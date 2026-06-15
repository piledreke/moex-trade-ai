#!/usr/bin/env python3
"""Smoke: min cash reserve enforced on buy."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from orchestration.schemas import TradeCandidate
from risk.risk_governor import RiskGovernor
from risk.trade_budget import TradeBudget


def main() -> int:
    gov = RiskGovernor(TradeBudget(0))
    c = TradeCandidate(
        decision_id="x",
        action="BUY",
        ticker="SBER",
        quantity=0,
        cash_rub=900_000,
        confidence=0.8,
        priority_score=0.8,
        reasoning="",
        tech_payload={"recommended_action": "BUY", "allow_action": True},
    )
    r = gov.evaluate_buy(
        c,
        {
            "cash_rub": 1_000_000,
            "equity_rub": 1_000_000,
            "positions": {},
            "prices": {"SBER": 250.0},
        },
    )
    assert not r.allowed or r.adjusted_cash_rub <= 1_000_000 * (1 - config.MIN_CASH_PCT) + 1
    print("OK: min cash respected", r.reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
