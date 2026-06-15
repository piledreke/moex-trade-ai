import pytest
from pydantic import ValidationError

from config import Settings


def test_round_trip_derived():
    s = Settings(ARENA_COMMISSION_PCT=0.0005)
    assert abs(s.arena_round_trip_cost_pct - 0.001) < 1e-9
    assert abs(s.stop_loss_pct_min - 0.3) < 1e-6


def test_commission_validator_rejects_bad_min_move():
    with pytest.raises(ValidationError):
        Settings(
            ARENA_COMMISSION_PCT=0.0005,
            ARENA_SLIPPAGE_BUFFER_PCT=0.0005,
            ARENA_MIN_PROFITABLE_MOVE_PCT=0.0010,
        )


def test_commission_validator_rejects_tight_max_stop():
    with pytest.raises(ValidationError):
        Settings(
            ARENA_COMMISSION_PCT=0.0005,
            STOP_LOSS_PCT_MAX_LONG=0.1,
        )
