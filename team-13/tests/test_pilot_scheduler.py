"""Pilot Stage 1 — scheduler, DRY_RUN, and legacy-path guards."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import config
from agents.contracts import NextWakePolicy
from alerting.wake_event_bus import WakeEventBus
from orchestration.decision_engine import DecisionEngine
from scheduling.agent_scheduler import AgentScheduler

MSK = timezone(timedelta(hours=3))


def test_scheduler_respects_max_sleep(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_NEXT_WAKE_POLICY", True)
    sched = AgentScheduler()
    policy = NextWakePolicy(
        min_sleep_minutes=5,
        max_sleep_minutes=20,
        urgency_hint="LOW",
    )
    now = datetime(2026, 5, 20, 12, 0, tzinfo=MSK)
    wake = sched._policy_to_wake_at(policy, now)
    assert (wake - now).total_seconds() <= 20 * 60 + 1


def test_scheduler_respects_urgency_hint(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_NEXT_WAKE_POLICY", True)
    sched = AgentScheduler()
    now = datetime(2026, 5, 20, 12, 0, tzinfo=MSK)
    low = sched._policy_to_wake_at(
        NextWakePolicy(min_sleep_minutes=20, max_sleep_minutes=60, urgency_hint="LOW"),
        now,
    )
    high = sched._policy_to_wake_at(
        NextWakePolicy(min_sleep_minutes=20, max_sleep_minutes=60, urgency_hint="HIGH"),
        now,
    )
    assert high < low


def test_no_double_wakeup(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "w.sqlite3"))
    bus = WakeEventBus(str(tmp_path / "w.sqlite3"))
    eid = bus.create_event("PRICE_ALERT", secid="SBER", priority="HIGH")
    assert eid is not None

    pending = bus.get_pending_events()
    assert len(pending) == 1
    bus.mark_processed([pending[0].id])

    again = bus.get_pending_events()
    assert again == []


def test_dry_run_blocks_arena_calls(monkeypatch, tmp_path):
    from execution.execution_gateway import ExecutionGateway
    from orchestration.schemas import TradeDecision
    from storage.ledger import Ledger

    monkeypatch.setattr(config, "DRY_RUN", True)
    arena = MagicMock()
    gw = ExecutionGateway(arena, Ledger(str(tmp_path / "gw.sqlite3")))
    d = TradeDecision(
        decision_id="pilot-1",
        action="BUY",
        ticker="SBER",
        quantity=1,
        cash_rub=1000.0,
        confidence=0.5,
        reasoning="pilot",
        risk_payload={"allowed": True},
        status="approved",
    )
    gw.execute([d], {"SBER": 250.0})
    arena.buy.assert_not_called()
    arena.sell.assert_not_called()


def test_pilot_does_not_trigger_legacy(monkeypatch, tmp_path):
    """Pilot flags: agentic on, legacy available but must not run."""
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "p.sqlite3"))
    monkeypatch.setattr(config, "DRY_RUN", True)
    monkeypatch.setattr(config, "ENABLE_AGENTIC_DECISIONS", True)
    monkeypatch.setattr(config, "DISABLE_LEGACY_DECISION_ENGINE", False)
    monkeypatch.setattr(config, "ENABLE_AGENT_SCHEDULER", True)
    monkeypatch.setattr(config, "ENABLE_LLM", False)

    legacy_called = {"n": 0}
    original_init = DecisionEngine.__init__

    def _spy_init(self, *args, **kwargs):
        legacy_called["n"] += 1
        return original_init(self, *args, **kwargs)

    from main import MoexTradeBot
    from orchestration.agentic_decision_engine import AgenticDecisionEngine

    async def _fast_cycle(self, **kwargs):
        return []

    with patch("main.is_trading_time", return_value=True), patch.object(
        DecisionEngine, "__init__", _spy_init
    ), patch.object(
        AgenticDecisionEngine,
        "collect_snapshots",
        return_value=({}, {}),
    ), patch.object(
        AgenticDecisionEngine,
        "run_cycle_decision",
        _fast_cycle,
    ):
        bot = MoexTradeBot()
        bot.news_client.get_all_signals = MagicMock(return_value={})
        bot.news_client.get_recent_news = MagicMock(return_value=[])
        bot.tech_client.get_recommendations = MagicMock(return_value={})
        bot.tech_client.get_market_context = MagicMock(return_value={})
        bot.tech_client.get_features_batch = MagicMock(return_value={})
        bot.arena.get_cash_balance = MagicMock(return_value=1_000_000.0)
        bot.arena.get_positions = MagicMock(return_value=[])
        bot.arena.get_trades = MagicMock(return_value=[])
        bot.market.get_all_prices = MagicMock(
            return_value={"SBER": {"LAST": 250.0}}
        )
        bot.run_cycle()
        assert legacy_called["n"] == 0
