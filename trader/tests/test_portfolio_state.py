"""Tests for portfolio_state helpers."""

from portfolio_state import (
    build_portfolio_state,
    count_open_longs,
    count_open_shorts,
    is_long_position,
    is_short_position,
    position_market_value,
    positions_from_arena,
)


def test_positions_from_arena_parses_direction():
    positions = positions_from_arena(
        [
            {"secid": "SBER", "position": 100, "average_price": 300, "direction": "B"},
            {"secid": "GAZP", "position": 50, "average_price": 150, "direction": "S"},
        ]
    )
    assert positions["SBER"]["direction"] == "B"
    assert positions["GAZP"]["direction"] == "S"


def test_signed_exposure_mixed_portfolio():
    positions = {
        "SBER": {"quantity": 100, "avg_price": 300, "direction": "B"},
        "GAZP": {"quantity": 50, "avg_price": 150, "direction": "S"},
    }
    prices = {"SBER": 310, "GAZP": 140}
    state = build_portfolio_state(positions, cash=100_000, prices=prices)
    assert state["long_value_rub"] == 100 * 310
    assert state["short_exposure_rub"] == 50 * 140
    assert state["positions_value_rub"] == 100 * 310 - 50 * 140
    assert count_open_longs(positions) == 1
    assert count_open_shorts(positions) == 1


def test_position_market_value_sign():
    long_pos = {"quantity": 10, "avg_price": 100, "direction": "B"}
    short_pos = {"quantity": 10, "avg_price": 100, "direction": "S"}
    assert position_market_value(long_pos, 110) > 0
    assert position_market_value(short_pos, 110) < 0
    assert is_long_position(long_pos)
    assert is_short_position(short_pos)
