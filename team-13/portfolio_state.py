"""Shared portfolio state helpers for trader and alert replanner."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# shared/ lives next to team-13 in the monorepo
_SHARED = Path(__file__).resolve().parents[1] / "shared"
if str(_SHARED) not in sys.path:
    sys.path.insert(0, str(_SHARED.parent))

import config
from arena_portfolio import (  # noqa: E402
    is_long_position,
    is_short_position,
    position_direction,
    position_market_value,
    position_unrealized_pnl_pct,
    positions_from_arena,
    signed_positions_value,
)


def count_open_longs(positions: dict[str, dict[str, Any]]) -> int:
    return sum(1 for p in positions.values() if is_long_position(p))


def count_open_shorts(positions: dict[str, dict[str, Any]]) -> int:
    return sum(1 for p in positions.values() if is_short_position(p))


def positions_from_arena_bot(arena_positions: list) -> dict[str, dict[str, Any]]:
    return positions_from_arena(arena_positions, bot_name=config.BOT_NAME)


def build_portfolio_state(
    positions: dict[str, dict[str, Any]],
    cash: float,
    prices: dict[str, float],
) -> dict[str, Any]:
    long_value = 0.0
    short_exposure = 0.0
    net_positions_value = signed_positions_value(positions, prices)
    for secid, pos in positions.items():
        price = prices.get(secid, pos.get("avg_price", 0))
        mv = position_market_value(pos, float(price or 0))
        if is_short_position(pos):
            short_exposure += abs(mv)
        elif is_long_position(pos):
            long_value += mv
    equity = cash + net_positions_value
    return {
        "cash_rub": cash,
        "equity_rub": equity,
        "positions_value_rub": net_positions_value,
        "long_value_rub": long_value,
        "short_exposure_rub": short_exposure,
        "positions": positions,
        "prices": prices,
    }


def portfolio_state_from_arena(
    arena,
    prices: dict[str, float],
) -> dict[str, Any]:
    """Build portfolio state from ArenaGo positions + cash."""
    cash = arena.get_cash_balance()
    positions = positions_from_arena_bot(arena.get_positions())
    if cash is None:
        cash = float(config.INITIAL_CAPITAL)
    return build_portfolio_state(positions, float(cash), prices)


def position_side_label(pos: dict[str, Any] | None) -> str:
    if is_short_position(pos):
        return "short"
    if is_long_position(pos):
        return "long"
    return "flat"
