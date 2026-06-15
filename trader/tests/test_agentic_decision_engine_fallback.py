"""Tests that invalid LLM responses do not crash the agentic cycle."""

from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

import pytest

import config
from agents.schemas import RawMetricsCompact, TickerDossier
from agents.ticker_analyst_agent import TickerAnalystAgent
from orchestration.agentic_decision_engine import AgenticDecisionEngine
from risk.trade_budget import TradeBudget
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


def _dossier(secid="SBER"):
    return TickerDossier(
        secid=secid,
        timestamp=datetime.now(MSK),
        session_phase="OPEN",
        market_status="TRADING",
        current_price=250.0,
        raw_metrics_compact=RawMetricsCompact(volume_zscore=2.0),
    )


def test_invalid_llm_returns_watch(monkeypatch):
    monkeypatch.setattr(config, "AGENTIC_FALLBACK_ON_LLM_ERROR", True)
    polza = MagicMock()
    polza.chat.return_value = "not valid json {{{"
    agent = TickerAnalystAgent(polza)
    decision, raw, status = agent.analyze(
        _dossier(),
        {"max_single_order_cash_rub": 120_000, "min_order_cash_rub": 100_000},
    )
    assert decision.action in ("WATCH", "HOLD")
    assert status == "fallback"


@pytest.mark.asyncio
async def test_engine_cycle_survives_llm_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AGENTIC_FALLBACK_ON_LLM_ERROR", True)
    monkeypatch.setattr(config, "ENABLE_LLM", True)
    monkeypatch.setattr(config, "POLZA_API_KEY", "test-key")
    monkeypatch.setattr(config, "TICKERS", ["SBER"])
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "test.sqlite3"))

    polza = MagicMock()
    polza.chat.return_value = "garbage"

    ledger = Ledger(str(tmp_path / "test.sqlite3"))
    engine = AgenticDecisionEngine(polza=polza, ledger=ledger)

    portfolio = {
        "cash_rub": 500_000,
        "equity_rub": 1_000_000,
        "positions": {},
        "prices": {"SBER": 250.0},
        "_allow_buys": True,
    }
    features = {
        "SBER": {
            "features": {"last_price": 250.0, "volume_zscore": 2.0},
            "ts": datetime.now(MSK).isoformat(),
            "data_quality": {},
        }
    }
    news = {"SBER": {"signal": "POSITIVE", "posts_count": 1, "recent_news": []}}

    result = await engine.run_cycle_decision(
        portfolio_state=portfolio,
        universe=["SBER"],
        algopack_snapshot=features,
        news_snapshot=news,
        marketdata={"SBER": {"LAST": 250.0}},
        recent_trades=[],
        trade_budget=TradeBudget(0, ledger),
    )
    assert isinstance(result, list)
