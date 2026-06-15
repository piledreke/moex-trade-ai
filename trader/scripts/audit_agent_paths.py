#!/usr/bin/env python3
"""Runtime audit: agent orchestration paths for NameError / import scope bugs."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "shared"))

import config
from debug_agent_trace import dbg, dbg_exception


def _portfolio() -> dict:
    return {
        "cash_rub": 1_000_000,
        "equity_rub": 1_000_000,
        "positions": {},
        "prices": {"SBER": 250.0, "GAZP": 120.0},
        "_allow_buys": True,
        "_allow_shorts": False,
    }


async def _audit_cascade_wake() -> None:
    from agents.schemas import PortfolioAgentDecision, TickerAgentDecision
    from orchestration.agentic_decision_engine import AgenticDecisionEngine
    from orchestration.cascade_runner import CascadeRunner

    engine = AgenticDecisionEngine.__new__(AgenticDecisionEngine)
    engine.tech = MagicMock()
    engine.news = MagicMock()
    engine.ledger = MagicMock()
    engine.ledger.start_agent_cycle.return_value = "audit-cycle-1"
    engine.dossier_builder = MagicMock()
    engine.dossier_builder.build_dossier.return_value = MagicMock(
        secid="SBER",
        current_position={"quantity": 0},
        data_quality=MagicMock(
            algopack_stale=False, marketdata_stale=False, overall_ok=True
        ),
    )
    engine.dossier_builder.build_market_session_dossier.return_value = MagicMock(
        portfolio_state=_portfolio(),
        risk_envelope={},
        daily_trade_context={},
        market_overview="",
        market_context={},
        tickers=[],
        open_positions=[],
    )
    hold = TickerAgentDecision(secid="SBER", action="HOLD", thesis="audit")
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
            return_value=({"SBER": {}}, {"SBER": {}}),
        ),
        patch.object(AgenticDecisionEngine, "_market_overview", return_value=""),
    ):
        runner = CascadeRunner(engine)
        out = await runner.run_wake_cycle(
            portfolio_state=_portfolio(),
            trigger_tickers=["SBER", "GAZP"],
            trade_budget=MagicMock(),
        )
    dbg("H2", "audit:cascade_wake", "ok", {"validated": len(out)})


def _audit_main_wake_cycle() -> None:
    from main import MoexTradeBot

    bot = MoexTradeBot.__new__(MoexTradeBot)
    bot._cycle_count = 0
    bot.portfolio = MagicMock()
    bot.portfolio.positions = {}
    bot.portfolio.cash_balance = 1e6
    bot.portfolio.sync_from_arena = MagicMock()
    bot.market = MagicMock()
    bot.market.get_all_prices.return_value = {
        "SBER": {"LAST": 250.0},
        "GAZP": {"LAST": 120.0},
    }
    bot.arena = MagicMock()
    bot.arena.get_cash_balance.return_value = 1e6
    bot.arena.get_positions.return_value = []
    bot.news_client = MagicMock()
    bot.news_client.get_all_signals.return_value = {}
    bot.tech_client = MagicMock()
    bot.tech_client.get_recommendations.return_value = {}
    bot.tech_client.get_market_context.return_value = {}
    bot.legacy_risk = MagicMock()
    bot.legacy_risk.check_position_alerts.return_value = []
    bot.ledger = MagicMock()
    bot.ledger.recent_orders.return_value = []
    bot.ledger.count_trades_today.return_value = 0
    bot.execution = MagicMock()
    bot.analytics = MagicMock()
    bot.analytics.print_report = MagicMock()
    bot._regime_agent = MagicMock()
    bot._regime_agent.regime_review_due.return_value = False
    bot._guardian_agent = MagicMock()
    bot.wake_bus = MagicMock()

    wake = MagicMock()
    wake.secid = "SBER"
    wake.priority = "HIGH"
    wake.payload = {}

    with patch("main._count_arena_trades_today", return_value=0):
        with patch("main.is_agent_trading_allowed", return_value=True):
            with patch("main.entry_window_allows", return_value=(True, "")):
                with patch.object(config, "ENABLE_CASCADE_WAKE_HANDLING", True):
                    with patch("main.CascadeRunner") as CascadeCls:
                        inst = CascadeCls.return_value
                        inst.run_wake_cycle = AsyncMock(return_value=[])
                        bot.run_cycle(
                            wake_events=[wake],
                            trigger_tickers=["SBER", "GAZP"],
                        )
                        CascadeCls.assert_called_once()
    dbg("H2", "audit:main_wake", "ok", {"cascade_called": True})


def _audit_alert_replanner() -> None:
    from orchestration.agentic_decision_engine import AgenticDecisionEngine

    tech, news = MagicMock(), MagicMock()
    with patch.object(
        AgenticDecisionEngine,
        "collect_snapshots",
        return_value=({"SBER": {}}, {}),
    ) as snap:
        AgenticDecisionEngine.collect_snapshots(tech, news, ["SBER"])
        snap.assert_called_once()
    dbg("H3", "audit:alert_replanner", "ok", {"import": AgenticDecisionEngine.__name__})


def _audit_agentic_targeted() -> None:
    from agents.schemas import PortfolioAgentDecision, TickerAgentDecision
    from orchestration.agentic_decision_engine import AgenticDecisionEngine

    engine = AgenticDecisionEngine.__new__(AgenticDecisionEngine)
    engine.tech = MagicMock()
    engine.news = MagicMock()
    engine.news.get_recent_news.return_value = []
    engine.ledger = MagicMock()
    engine.ledger.start_agent_cycle.return_value = "c-audit"
    engine.dossier_builder = MagicMock()
    engine.dossier_builder.build_dossier.return_value = MagicMock(
        secid="SBER",
        current_position={"quantity": 0},
        data_quality=MagicMock(
            algopack_stale=False, marketdata_stale=False, overall_ok=True
        ),
    )
    engine.dossier_builder.build_market_session_dossier.return_value = MagicMock(
        portfolio_state=_portfolio(),
        risk_envelope={},
        daily_trade_context={},
        market_overview="",
        market_context={},
        tickers=[],
        open_positions=[],
    )
    hold = TickerAgentDecision(secid="SBER", action="HOLD", thesis="x")
    engine.ticker_agent = MagicMock()
    engine.ticker_agent.analyze_batch = AsyncMock(return_value=[(hold, "", "ok")])
    engine.portfolio_agent = MagicMock()
    engine.portfolio_agent.decide = MagicMock(
        return_value=(PortfolioAgentDecision(portfolio_comment="audit"), "", "ok")
    )
    engine.trace = None

    with patch.object(AgenticDecisionEngine, "_market_overview", return_value=""):
        out = asyncio.run(
            engine.run_targeted_cycle(
                portfolio_state=_portfolio(),
                trigger_tickers=["SBER"],
                wake_events=[],
                marketdata={"SBER": {}},
            )
        )
    dbg("H4", "audit:agentic_targeted", "ok", {"n": len(out)})


def main() -> int:
    dbg("H0", "audit:start", "agent path audit", {"cascade": config.ENABLE_CASCADE_WAKE_HANDLING})
    checks = [
        ("cascade_wake", lambda: asyncio.run(_audit_cascade_wake())),
        ("main_wake", _audit_main_wake_cycle),
        ("alert_replanner", _audit_alert_replanner),
        ("agentic_targeted", _audit_agentic_targeted),
    ]
    failed = []
    for name, fn in checks:
        try:
            fn()
            dbg("H1", f"audit:{name}", "passed", {})
        except Exception as e:
            failed.append(name)
            dbg_exception("H1", f"audit:{name}", e)
    dbg("H0", "audit:done", "summary", {"failed": failed, "ok": len(checks) - len(failed)})
    if failed:
        print("AUDIT FAILED:", ", ".join(failed))
        return 1
    print("AUDIT OK: all agent paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
