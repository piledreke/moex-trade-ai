"""Shared Arena portfolio parsing for team-13 and MoexTradingAgent."""

from __future__ import annotations

from typing import Any


def position_direction(pos: dict[str, Any] | None) -> str:
    if not pos:
        return "B"
    direction = str(pos.get("direction", "B") or "B").upper()
    return "S" if direction == "S" else "B"


def is_long_position(pos: dict[str, Any] | None) -> bool:
    if not pos:
        return False
    return int(pos.get("quantity", 0) or 0) > 0 and position_direction(pos) != "S"


def is_short_position(pos: dict[str, Any] | None) -> bool:
    if not pos:
        return False
    return int(pos.get("quantity", 0) or 0) > 0 and position_direction(pos) == "S"


def position_market_value(pos: dict[str, Any], price: float) -> float:
    qty = int(pos.get("quantity", 0) or 0)
    if qty <= 0:
        return 0.0
    px = float(price or pos.get("avg_price", 0) or 0)
    if is_short_position(pos):
        return -qty * px
    return qty * px


def position_unrealized_pnl_pct(
    pos: dict[str, Any],
    last_price: float,
) -> float | None:
    qty = int(pos.get("quantity", 0) or 0)
    avg = float(pos.get("avg_price", 0) or 0)
    if qty <= 0 or avg <= 0 or last_price <= 0:
        return None
    if is_short_position(pos):
        return (avg - last_price) / avg * 100.0
    return (last_price - avg) / avg * 100.0


def positions_from_arena(
    arena_positions: list,
    *,
    bot_name: str = "",
) -> dict[str, dict[str, Any]]:
    positions: dict[str, dict[str, Any]] = {}
    for pos in arena_positions:
        secid = pos.get("secid")
        if secid and pos.get("position", 0) != 0:
            direction = str(pos.get("direction", "B") or "B").upper()
            positions[str(secid).upper()] = {
                "quantity": pos.get("position", 0),
                "avg_price": pos.get("average_price", 0),
                "bot": pos.get("bot", bot_name),
                "direction": "S" if direction == "S" else "B",
            }
    return positions


def signed_positions_value(
    positions: dict[str, dict[str, Any]],
    prices: dict[str, float],
) -> float:
    total = 0.0
    for secid, pos in positions.items():
        price = prices.get(secid, pos.get("avg_price", 0))
        total += position_market_value(pos, float(price or 0))
    return total
