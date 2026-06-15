"""Wake-driven cascade: TickerAnalyst → optional PortfolioManager → Risk → Execution."""

from __future__ import annotations

import asyncio
from typing import Any

import config
from agents.schemas import TickerAgentDecision, ValidatedTradeDecision
from orchestration.agentic_decision_engine import AgenticDecisionEngine
from risk.risk_governor import RiskGovernor
from risk.trade_budget import TradeBudget

ACTIONABLE = frozenset(
    {
        "BUY",
        "ADD",
        "TRIM",
        "EXIT",
        "SHORT",
        "ADD_SHORT",
        "COVER",
        "TRIM_SHORT",
    }
)


def is_actionable(decision: TickerAgentDecision) -> bool:
    return decision.action in ACTIONABLE


class CascadeRunner:
    def __init__(self, engine: AgenticDecisionEngine | None = None):
        self.engine = engine or AgenticDecisionEngine()

    async def run_wake_cycle(
        self,
        *,
        portfolio_state: dict,
        trigger_tickers: list[str],
        wake_payload_by_secid: dict[str, dict] | None = None,
        trade_budget: TradeBudget | None = None,
        market_context: dict | None = None,
    ) -> list[ValidatedTradeDecision]:
        tickers = list(dict.fromkeys(t.upper() for t in trigger_tickers))[
            : config.CASCADE_MAX_TICKERS_PER_CYCLE
        ]
        if not tickers:
            return []

        algopack, news = AgenticDecisionEngine.collect_snapshots(
            self.engine.tech, self.engine.news, tickers
        )
        md = {t: {} for t in tickers}
        tech_recs = self.engine.tech.get_recommendations() if self.engine.tech else {}
        recent_trades: list[dict] = []

        validated = await self.engine.run_targeted_cycle(
            portfolio_state=portfolio_state,
            trigger_tickers=tickers,
            wake_events=[],
            marketdata=md,
            trade_budget=trade_budget,
            market_context=market_context,
            tech_recommendations=tech_recs,
            recent_trades=recent_trades,
            wake_payload_by_secid=wake_payload_by_secid,
            skip_portfolio_if_no_actionable=config.SKIP_PORTFOLIO_MANAGER_IF_NO_ACTIONABLE
            and config.ENABLE_CASCADE_WAKE_HANDLING,
        )
        return validated
