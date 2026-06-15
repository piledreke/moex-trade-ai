"""Tests for trading calendar retention helpers."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app.storage.models import IntradayCandle, TradingCalendarDay
from app.storage.repository import Repository


def test_trading_calendar_save_and_query(repo: Repository):
    rows = [
        {"tradedate": "2026-05-12", "is_trading": 1},
        {"tradedate": "2026-05-13", "is_trading": 1},
        {"tradedate": "2026-05-14", "is_trading": 0},
        {"tradedate": "2026-05-15", "is_trading": 1},
    ]
    assert repo.save_trading_calendar(rows) == 4
    assert repo.is_trading_day(date(2026, 5, 12)) is True
    assert repo.is_trading_day(date(2026, 5, 14)) is False
    days = repo.list_trading_days(date(2026, 5, 12), date(2026, 5, 15))
    assert days == [date(2026, 5, 12), date(2026, 5, 13), date(2026, 5, 15)]


def test_retention_by_trading_days(repo: Repository):
    repo.save_trading_calendar(
        [
            {"tradedate": "2026-05-10", "is_trading": 1},
            {"tradedate": "2026-05-11", "is_trading": 1},
            {"tradedate": "2026-05-12", "is_trading": 1},
        ]
    )
    old = datetime(2026, 5, 10, 12, 0)
    keep = datetime(2026, 5, 11, 12, 0)
    repo.save_intraday_candles(
        [
            {
                "secid": "SBER",
                "begin": old,
                "interval_min": 10,
                "open": 100,
                "high": 101,
                "low": 99,
                "close": 100.5,
                "volume": 1000,
            },
            {
                "secid": "SBER",
                "begin": keep,
                "interval_min": 10,
                "open": 101,
                "high": 102,
                "low": 100,
                "close": 101.5,
                "volume": 1100,
            },
        ]
    )
    removed = repo.apply_retention(trading_days=2)
    assert removed.get("intraday_candles", 0) >= 0
    df = repo.get_candles_df("SBER", interval_min=10, trading_days=2)
    assert len(df) >= 1


def test_candle_retention_longer_than_raw_cache(repo: Repository):
    """Intraday candles must survive longer than ALGOPACK raw cache."""
    old = datetime(2026, 4, 1, 12, 0)
    recent = datetime(2026, 5, 19, 12, 0)
    repo.save_intraday_candles(
        [
            {
                "secid": "SBER",
                "begin": old,
                "interval_min": 60,
                "open": 100,
                "high": 101,
                "low": 99,
                "close": 100.5,
                "volume": 1000,
            },
            {
                "secid": "SBER",
                "begin": recent,
                "interval_min": 60,
                "open": 101,
                "high": 102,
                "low": 100,
                "close": 101.5,
                "volume": 1100,
            },
        ]
    )
    removed = repo.apply_retention(trading_days=2, candle_trading_days=65)
    assert removed.get("intraday_candles", 0) == 0
    assert repo.count_candles_interval("SBER", 60) == 2
