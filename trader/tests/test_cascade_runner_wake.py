"""Regression: CascadeRunner must resolve AgenticDecisionEngine at runtime."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from agents.schemas import PortfolioAgentDecision, TickerAgentDecision
from orchestration.agentic_decision_engine import AgenticDecisionEngine
from orchestration.cascade_runner import CascadeRunner


def test_run_wake_cycle_collect_snapshots_no_name_error():
    engine = AgenticDecisionEngine.__new__(AgenticDecisionEngine)
    engine.tech = MagicMock()
    engine.news = MagicMock()
    engine.ledger = MagicMock()
    engine.ledger.start_agent_cycle.return_value = "test-cycle-1"
    engine.dossier_builder = MagicMock()
    engine.dossier_builder.build_dossier.return_value = MagicMock(
        secid="SBER",
        current_position={"quantity": 0},
        data_quality=MagicMock(
            algopack_stale=False, marketdata_stale=False, overall_ok=True
        ),
    )
    engine.dossier_builder.build_market_session_dossier.return_value = MagicMock(
        portfolio_state={"positions": {}, "cash_rub": 1e6, "equity_rub": 1e6},
        risk_envelope={},
        daily_trade_context={},
        market_overview="",
        market_context={},
        tickers=[],
        open_positions=[],
    )
    hold = TickerAgentDecision(secid="SBER", action="HOLD", thesis="t")
    engine.ticker_agent = MagicMock()
    engine.ticker_agent.analyze_batch = AsyncMock(return_value=[(hold, "", "ok")])
    engine.portfolio_agent = MagicMock()
    engine.portfolio_agent.decide = MagicMock(
        return_value=(PortfolioAgentDecision(portfolio_comment="audit"), "", "ok")
    )
    engine.trace = None

    with (
        patch.object(
            AgenticDecisionEngine,
            "collect_snapshots",
            return_value=({"SBER": {}}, {}),
        ) as snap,
        patch.object(AgenticDecisionEngine, "_market_overview", return_value=""),
    ):
        out = asyncio.run(
            CascadeRunner(engine).run_wake_cycle(
                portfolio_state={"positions": {}, "cash_rub": 1e6, "equity_rub": 1e6},
                trigger_tickers=["SBER"],
            )
        )
    assert snap.call_count >= 1
    assert out == []
