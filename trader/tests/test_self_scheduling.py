from datetime import datetime, timedelta, timezone

import config
from agents.contracts import NextWakePolicy
from scheduling.agent_scheduler import AgentScheduler

MSK = timezone(timedelta(hours=3))


def test_policy_respects_max_sleep(monkeypatch):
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


def test_high_urgency_shortens_sleep(monkeypatch):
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


def test_compute_next_wake_has_safety_cap(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENABLE_AGENT_SCHEDULER", True)
    monkeypatch.setattr(config, "SAFETY_MAX_SLEEP_MINUTES", 30)
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "s.sqlite3"))
    from storage.ledger import Ledger

    Ledger(str(tmp_path / "s.sqlite3"))
    sched = AgentScheduler()
    now = datetime(2026, 5, 20, 12, 0, tzinfo=MSK)
    nxt = sched.compute_next_wake(now)
    assert (nxt - now).total_seconds() <= 30 * 60 + 5
