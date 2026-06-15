import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import config
from agents.schemas import TickerAgentDecision
from orchestration.agentic_decision_engine import AgenticDecisionEngine


def test_skip_portfolio_when_all_hold(monkeypatch):
    monkeypatch.setattr(config, "SKIP_PORTFOLIO_MANAGER_IF_NO_ACTIONABLE", True)
    engine = AgenticDecisionEngine.__new__(AgenticDecisionEngine)
    engine.ledger = MagicMock()
    engine.ledger.start_agent_cycle.return_value = "c1"
    engine.dossier_builder = MagicMock()
    engine.dossier_builder.build_dossier.return_value = MagicMock(
        secid="SBER",
        current_position={"quantity": 0},
        data_quality=MagicMock(algopack_stale=False, marketdata_stale=False, overall_ok=True),
    )
    engine.dossier_builder.build_market_session_dossier.return_value = MagicMock(
        portfolio_state={"positions": {}},
        risk_envelope={},
        daily_trade_context={},
        market_overview="",
        market_context={},
        tickers=[],
        open_positions=[],
    )
    engine.tech = MagicMock()
    engine.news = MagicMock()
    engine.news.get_recent_news.return_value = []
    engine.ticker_agent = MagicMock()
    hold = TickerAgentDecision(secid="SBER", action="HOLD", thesis="wait")
    engine.ticker_agent.analyze_batch = AsyncMock(
        return_value=[(hold, "", "approved")]
    )
    engine.portfolio_agent = MagicMock()
    engine.portfolio_agent.decide = MagicMock()
    engine.risk_governor_validate = MagicMock()
    engine.trace = None

    with patch.object(
        AgenticDecisionEngine,
        "_market_overview",
        return_value="",
    ):
        result = asyncio.run(
            engine.run_cycle_decision(
                portfolio_state={"positions": {}, "cash_rub": 1e6, "equity_rub": 1e6},
                universe=["SBER"],
                algopack_snapshot={"SBER": {}},
                news_snapshot={"SBER": {}},
                marketdata={"SBER": {}},
                recent_trades=[],
                skip_portfolio_if_no_actionable=True,
            )
        )
    engine.portfolio_agent.decide.assert_not_called()
    assert result == []
