"""MOEX schedule integration in entry_window_allows."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

import config
from risk.entry_gates import entry_window_allows

MSK = timezone(timedelta(hours=3))


def test_entry_blocked_outside_agent_window(monkeypatch):
    monkeypatch.setattr(config, "MARKET_SCHEDULE_ENABLED", True)
    monkeypatch.setattr(config, "MARKET_SCHEDULE_USE_CALENDAR", False)
    dt = datetime(2026, 5, 20, 23, 0, tzinfo=MSK)  # Tuesday after 22:50
    ok, reason = entry_window_allows(dt)
    assert not ok
    assert "MOEX" in reason or "trading" in reason.lower()
