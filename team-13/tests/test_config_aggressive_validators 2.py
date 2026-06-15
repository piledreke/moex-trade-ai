import pytest
from pydantic import ValidationError

from config import Settings


def test_min_order_slots_validator():
    with pytest.raises(ValidationError, match="MIN_ORDER"):
        Settings(
            MIN_ORDER_CASH_RUB=200_000,
            MAX_OPEN_POSITIONS=8,
            INITIAL_CAPITAL_RUB=1_000_000,
            MAX_SINGLE_ORDER_PCT=0.15,
            MAX_SINGLE_ORDER_CASH_RUB=0,
            MIN_CASH_PCT=0.05,
            HARD_DAILY_TRADE_LIMIT=180,
            SOFT_DAILY_TRADE_LIMIT=120,
            RESERVED_EXIT_TRADES=25,
            DEFAULT_STRONG_ORDER_CASH_RUB=150_000,
        )


def test_aggressive_profile_applies():
    s = Settings(
        ENABLE_AGGRESSIVE_INTRADAY=True,
        INITIAL_CAPITAL_RUB=1_000_000,
        MAX_SINGLE_ORDER_PCT=0.12,
        MAX_SINGLE_ORDER_CASH_RUB=0,
        MIN_ORDER_CASH_RUB=100_000,
        MIN_CASH_PCT=0.05,
        MAX_OPEN_POSITIONS=8,
        HARD_DAILY_TRADE_LIMIT=180,
        SOFT_DAILY_TRADE_LIMIT=120,
        RESERVED_EXIT_TRADES=25,
        DEFAULT_STRONG_ORDER_CASH_RUB=150_000,
    )
    assert s.max_trades_per_cycle == 4
    assert s.scheduled_review_interval_minutes == 45
    assert s.aggressive_fast_path is False
    assert s.default_strong_order_cash_rub == 150_000
