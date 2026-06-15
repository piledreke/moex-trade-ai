"""Tests for MOEX market session hours."""

from __future__ import annotations

from datetime import date, time

from app.calendar.market_hours import market_hours_for_date
from app.calendar.trading_calendar import TradingCalendarService


def test_weekday_full_session():
    hours = market_hours_for_date(date(2026, 5, 20), is_trading=True)
    assert hours is not None
    assert hours.session_kind == "full"
    assert hours.open_time == time(7, 0)
    assert hours.close_time == time(23, 50)


def test_saturday_short_session():
    hours = market_hours_for_date(date(2026, 5, 16), is_trading=True)
    assert hours is not None
    assert hours.session_kind == "short"
    assert hours.open_time == time(10, 0)
    assert hours.close_time == time(19, 0)


def test_non_trading_day():
    assert market_hours_for_date(date(2026, 5, 14), is_trading=False) is None


def test_calendar_service_market_hours(repo, monkeypatch):
    repo.save_trading_calendar(
        [
            {"tradedate": "2026-05-20", "is_trading": 1},
            {"tradedate": "2026-05-16", "is_trading": 1, "session_end": "18:45"},
        ]
    )

    class _Client:
        def fetch_stock_calendar(self, **kwargs):
            return []

    cal = TradingCalendarService(repo, _Client())
    monkeypatch.setattr(cal, "ensure_synced", lambda: None)

    full = cal.market_hours_for_date(date(2026, 5, 20))
    assert full and full.session_kind == "full"
    short = cal.market_hours_for_date(date(2026, 5, 16))
    assert short and short.session_kind == "short"
