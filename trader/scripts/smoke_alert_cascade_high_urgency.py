#!/usr/bin/env python3
"""Smoke: ticker_to_intents fast path for HIGH urgency."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from agents.schemas import TickerAgentDecision
from agents.ticker_to_intents import ticker_decisions_to_portfolio


def main() -> int:
    pf = ticker_decisions_to_portfolio(
        [
            TickerAgentDecision(
                secid="GAZP", action="BUY", desired_cash_rub=100_000, thesis="wake"
            )
        ],
        {"positions": {}, "_allow_buys": True},
        comment="HIGH urgency fast path",
    )
    assert pf.decisions and "fast path" in pf.portfolio_comment.lower(), pf
    print("OK: fast path intents", len(pf.decisions))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
