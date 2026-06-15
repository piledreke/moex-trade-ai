"""Parity tests for shared arena_portfolio module."""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from arena_portfolio import (
    is_short_position,
    position_market_value,
    positions_from_arena,
    signed_positions_value,
)
from portfolio_state import build_portfolio_state, is_short_position as ps_short


def test_positions_from_arena_direction():
    pos = positions_from_arena(
        [{"secid": "SBER", "position": 10, "average_price": 300, "direction": "S"}]
    )
    assert pos["SBER"]["direction"] == "S"


def test_portfolio_state_matches_shared_helpers():
    positions = {
        "SBER": {"quantity": 100, "avg_price": 300, "direction": "B"},
        "GAZP": {"quantity": 50, "avg_price": 150, "direction": "S"},
    }
    prices = {"SBER": 310, "GAZP": 160}
    state = build_portfolio_state(positions, 500_000, prices)
    assert state["long_value_rub"] == 100 * 310
    assert state["short_exposure_rub"] == 50 * 160
    assert state["positions_value_rub"] == signed_positions_value(positions, prices)
    assert is_short_position(positions["GAZP"]) == ps_short(positions["GAZP"])
    assert position_market_value(positions["GAZP"], 160) < 0
