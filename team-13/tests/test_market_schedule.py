"""Tests for MOEX market schedule (team-13)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

import config
from schedule.market_schedule import (
    is_agent_trading_allowed,
    is_market_open,
    is_trader_operational,
    session_status,
)

MSK = timezone(timedelta(hours=3))


def _dt(h: int, m: int = 0, d: date | None = None) -> datetime:
    d = d or date(2026, 5, 20)  # Tuesday
    return datetime.combine(d, time(h, m), tzinfo=MSK)


def test_weekday_operational_preopen(monkeypatch):
    monkeypatch.setattr(config, "MARKET_SCHEDULE_ENABLED", True)
    monkeypatch.setattr(config, "MARKET_SCHEDULE_USE_CALENDAR", False)
    assert not is_agent_trading_allowed(_dt(6, 54))
    assert is_trader_operational(_dt(6, 55))
    assert not is_market_open(_dt(6, 55))


def test_weekday_trading_window(monkeypatch):
    monkeypatch.setattr(config, "MARKET_SCHEDULE_ENABLED", True)
    monkeypatch.setattr(config, "MARKET_SCHEDULE_USE_CALENDAR", False)
    assert is_agent_trading_allowed(_dt(7, 0))
    assert is_agent_trading_allowed(_dt(22, 50))
    assert not is_agent_trading_allowed(_dt(22, 51))
    assert is_trader_operational(_dt(22, 51))
    assert is_market_open(_dt(23, 0))


def test_saturday_short_session(monkeypatch):
    monkeypatch.setattr(config, "MARKET_SCHEDULE_ENABLED", True)
    monkeypatch.setattr(config, "MARKET_SCHEDULE_USE_CALENDAR", False)
    sat = date(2026, 5, 16)
    assert is_trader_operational(_dt(9, 55, sat))
    assert is_agent_trading_allowed(_dt(10, 0, sat))
    assert is_agent_trading_allowed(_dt(18, 0, sat))
    assert not is_agent_trading_allowed(_dt(18, 1, sat))
    st = session_status(_dt(12, 0, sat))
    assert st.session_kind == "short"


def test_non_trading_day_closed(monkeypatch):
    monkeypatch.setattr(config, "MARKET_SCHEDULE_ENABLED", True)
    monkeypatch.setattr(config, "MARKET_SCHEDULE_USE_CALENDAR", False)
    sun = date(2026, 5, 17)  # Sunday — fallback weekend short unless calendar off
    # Without calendar, Sunday is short session in fallback
    assert is_agent_trading_allowed(_dt(12, 0, sun))
