"""Tests for agent prompts, payloads, and dossier data contract."""

from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock

import config
from agents.portfolio_manager_agent import build_portfolio_manager_payload
from agents.prompts import portfolio_manager_system_prompt, ticker_analyst_system_prompt
from agents.schemas import MarketSessionDossier, PortfolioAgentDecision, TickerAgentDecision, TickerDossier
from agents.ticker_dossier import (
    TickerDossierBuilder,
    build_market_context_summary,
    compute_risk_envelope,
    session_phase,
)
from orchestration.agentic_decision_engine import AgenticDecisionEngine

MSK = timezone(timedelta(hours=3))


def test_ticker_prompt_contains_json_schema():
    prompt = ticker_analyst_system_prompt()
    assert "JSON SCHEMA" in prompt
    assert '"action"' in prompt or "action" in prompt
    assert "DOSSIER FIELD GUIDE" in prompt
    assert "timeframe_views" in prompt


def test_portfolio_prompt_contains_json_schema():
    prompt = portfolio_manager_system_prompt()
    assert "JSON SCHEMA" in prompt
    assert "decisions" in prompt


def test_hi2_production_keys_in_dossier():
    builder = TickerDossierBuilder()
    dossier = builder.build_dossier(
        secid="SBER",
        portfolio_state={"positions": {}, "cash_rub": 500000, "equity_rub": 1000000},
        algopack_data={"features": {"last_price": 250.0}},
        tech_features={
            "features": {"last_price": 250.0},
            "hi2": {
                "hhi_active_buy": 1800.0,
                "hhi_active_sell": 1200.0,
                "hhi_volume": 2100.0,
            },
            "ts": datetime.now(MSK).isoformat(),
        },
        news_signal=None,
        recent_news=[],
        marketdata={"LAST": 250.0},
        recent_bot_trades=[],
    )
    assert "hhi_active_buy" in dossier.hi2_summary
    assert dossier.raw_metrics_compact.hhi_metrics.get("hhi_active_buy") == 1800.0


def test_technical_score_from_recommendation():
    builder = TickerDossierBuilder()
    dossier = builder.build_dossier(
        secid="SBER",
        portfolio_state={"positions": {}, "cash_rub": 500000, "equity_rub": 1000000},
        algopack_data={"features": {"last_price": 250.0}, "ts": datetime.now(MSK).isoformat()},
        tech_features={"features": {"last_price": 250.0}, "ts": datetime.now(MSK).isoformat()},
        news_signal=None,
        recent_news=[],
        marketdata={"LAST": 250.0},
        recent_bot_trades=[],
        tech_recommendation={
            "technical_score": 68.5,
            "recommended_action": "BUY",
        },
    )
    assert dossier.raw_metrics_compact.technical_score == 68.5
    assert dossier.raw_metrics_compact.recommended_action == "BUY"


def test_market_relative_uses_universe_avg():
    builder = TickerDossierBuilder()
    dossier = builder.build_dossier(
        secid="SBER",
        portfolio_state={"positions": {}, "cash_rub": 500000, "equity_rub": 1000000},
        algopack_data={},
        tech_features={
            "features": {"intraday_return_from_open": 0.015},
            "ts": datetime.now(MSK).isoformat(),
        },
        news_signal=None,
        recent_news=[],
        marketdata={"LAST": 250.0},
        recent_bot_trades=[],
        market_context={"universe_avg_return_pct": 0.5},
    )
    assert "universe avg" in dossier.market_relative


def test_session_phase_closed_on_non_trading_day():
    phase = session_phase(
        datetime(2026, 5, 19, 12, 0, tzinfo=MSK),
        {"is_trading_day": False},
    )
    assert phase == "CLOSED"


def test_position_pnl_in_dossier():
    builder = TickerDossierBuilder()
    dossier = builder.build_dossier(
        secid="SBER",
        portfolio_state={
            "positions": {"SBER": {"quantity": 100, "avg_price": 240.0}},
            "cash_rub": 500000,
            "equity_rub": 1000000,
        },
        algopack_data={"features": {"last_price": 250.0}},
        tech_features={"features": {"last_price": 250.0}, "ts": datetime.now(MSK).isoformat()},
        news_signal=None,
        recent_news=[],
        marketdata={"LAST": 250.0},
        recent_bot_trades=[],
    )
    assert dossier.current_position["unrealized_pnl_pct"] == round((250 - 240) / 240 * 100, 2)
    assert dossier.current_position["unrealized_pnl_rub"] == 1000.0


def test_risk_envelope_has_entry_window_fields():
    env = compute_risk_envelope({"equity_rub": 1_000_000, "cash_rub": 500_000})
    assert "entry_window_ok" in env
    assert "entry_window_reason" in env
    assert "enable_short_trading" in env
    assert "allow_shorts" in env
    assert "max_short_position_cash_rub" in env


def test_market_context_summary():
    summary = build_market_context_summary(
        {
            "regime_label": "bear",
            "regime_allow_new_longs": False,
            "universe_avg_return_pct": -1.2,
            "breadth_below_vwap": 0.65,
        }
    )
    assert summary["regime_label"] == "bear"
    assert summary["regime_allow_new_longs"] is False


def test_slim_pm_payload_excludes_full_dossiers():
    td = TickerDossier(
        secid="SBER",
        timestamp=datetime.now(MSK),
        session_phase="OPEN",
        market_status="TRADING",
        current_price=250.0,
    )
    session = MarketSessionDossier(
        timestamp=datetime.now(MSK),
        session_phase="OPEN",
        portfolio_state={"cash_rub": 500000, "_allow_buys": True, "positions": {}},
        market_overview="test overview",
        market_context={"regime_label": "bull", "regime_allow_new_longs": True},
        tickers=[td],
        open_positions=[],
        risk_envelope={"entry_window_ok": True, "entry_window_reason": "OK"},
        daily_trade_context={"trades_today": 0},
    )
    decisions = [
        TickerAgentDecision(secid="SBER", action="WATCH", thesis="wait"),
    ]
    payload = build_portfolio_manager_payload(session, decisions)
    assert "market_context" in payload
    assert payload["market_context"]["regime_label"] == "bull"
    assert "ticker_decisions" in payload
    assert "market_session" not in payload
    assert "tickers" not in payload
    assert payload["constraints"]["MAX_TRADES_PER_CYCLE"] == config.MAX_TRADES_PER_CYCLE


def test_slim_payload_smaller_than_full_session_dump():
    builder = TickerDossierBuilder()
    tickers = []
    for secid in ("SBER", "GAZP", "LKOH"):
        tickers.append(
            builder.build_dossier(
                secid=secid,
                portfolio_state={"positions": {}, "cash_rub": 500000, "equity_rub": 1000000},
                algopack_data={
                    "features": {"last_price": 250.0, "volume_zscore": 2.0},
                    "timeframes": {"5m": {"trend": "up"}, "10m": {"trend": "up"}},
                    "bars_compact": {"10m": [["2026-05-19T10:00", 248, 250, 247, 249, 1000]]},
                    "ts": datetime.now(MSK).isoformat(),
                },
                tech_features={
                    "features": {"last_price": 250.0, "volume_zscore": 2.0},
                    "timeframes": {"5m": {"trend": "up"}, "10m": {"trend": "up"}},
                    "bars_compact": {"10m": [["2026-05-19T10:00", 248, 250, 247, 249, 1000]]},
                    "ts": datetime.now(MSK).isoformat(),
                },
                news_signal={"signal": "POSITIVE", "posts_count": 1},
                recent_news=[{"final_llm_summary": "Good news " * 20}],
                marketdata={"LAST": 250.0},
                recent_bot_trades=[],
            )
        )
    session = builder.build_market_session_dossier(
        tickers=tickers,
        portfolio_state={"cash_rub": 500000, "positions": {}, "_allow_buys": True},
        risk_envelope=compute_risk_envelope({"equity_rub": 1_000_000, "cash_rub": 500_000}),
        daily_trade_context={"trades_today": 0},
        market_overview="overview",
        market_context={"regime_label": "bull"},
    )
    decisions = [TickerAgentDecision(secid=t.secid, action="WATCH", thesis="t") for t in tickers]
    slim = json.dumps(build_portfolio_manager_payload(session, decisions))
    full = json.dumps(
        {
            "market_session": session.model_dump(mode="json"),
            "ticker_decisions": [d.model_dump(mode="json") for d in decisions],
        }
    )
    assert len(slim) < len(full) * 0.5


def test_market_overview_includes_regime_fields():
    engine = AgenticDecisionEngine()
    overview = engine._market_overview(
        [],
        {
            "regime_label": "bear",
            "regime_allow_new_longs": False,
            "session_open": True,
            "is_trading_day": True,
            "breadth_below_vwap": 0.7,
            "universe_avg_return_pct": -0.5,
            "hi2_elevated_tickers": 3,
        },
    )
    assert "allow_new_longs=False" in overview
    assert "hi2_elevated=3" in overview
