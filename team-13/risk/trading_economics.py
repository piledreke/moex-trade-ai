"""ArenaGo commission and net PnL economics — single formula layer."""

from __future__ import annotations

import config

# Tier sizing thresholds (RUB)
TIER_PROBE_MAX = 110_000.0
TIER_NORMAL_MAX = 140_000.0


def round_trip_cost_pct() -> float:
    return config.ARENA_ROUND_TRIP_COST_PCT


def round_trip_cost_pct_points() -> float:
    return round_trip_cost_pct() * 100.0


def effective_breakeven_pct() -> float:
    return round_trip_cost_pct() + config.ARENA_SLIPPAGE_BUFFER_PCT


def effective_breakeven_pct_points() -> float:
    return effective_breakeven_pct() * 100.0


def min_profitable_move_pct_points() -> float:
    return config.ARENA_MIN_PROFITABLE_MOVE_PCT * 100.0


def commission_rub(order_value_rub: float) -> float:
    return max(0.0, order_value_rub) * config.ARENA_COMMISSION_PCT


def expected_value_pct(
    target_move_pct: float,
    stop_loss_pct: float,
    win_probability: float,
) -> float:
    """Expected value in percent points (after round-trip + slippage)."""
    target = _to_pct_points(target_move_pct)
    stop = _to_pct_points(stop_loss_pct)
    wp = max(0.0, min(1.0, win_probability))
    costs = round_trip_cost_pct_points() + config.ARENA_SLIPPAGE_BUFFER_PCT * 100.0
    return (target * wp) - (stop * (1.0 - wp)) - costs


def expected_net_after_commission(
    target_move_pct: float,
    stop_loss_pct: float,
    win_probability: float,
) -> float:
    return expected_value_pct(target_move_pct, stop_loss_pct, win_probability)


def net_pnl_rub(
    gross_pnl_rub: float,
    entry_value_rub: float,
    exit_value_rub: float,
) -> tuple[float, float]:
    """Return (net_pnl, total_commission)."""
    total_commission = commission_rub(entry_value_rub) + commission_rub(exit_value_rub)
    return gross_pnl_rub - total_commission, total_commission


def net_rr_ratio(target_move_pct: float, stop_loss_pct: float) -> float:
    target = _to_pct_points(target_move_pct)
    stop = _to_pct_points(stop_loss_pct)
    if stop <= 0:
        return 0.0
    costs = round_trip_cost_pct_points() + config.ARENA_SLIPPAGE_BUFFER_PCT * 100.0
    net_up = target - costs
    net_down = stop + costs
    if net_down <= 0:
        return 0.0
    return net_up / net_down


def tier_for_cash(cash_rub: float) -> str:
    if cash_rub <= TIER_PROBE_MAX:
        return "PROBE"
    if cash_rub <= TIER_NORMAL_MAX:
        return "NORMAL"
    return "STRONG"


def tier_requirements(tier: str) -> dict[str, float]:
    """Min target / max stop / min net expected in percent points."""
    tiers = {
        "PROBE": {
            "min_target_move_pct": 0.25,
            "max_stop_loss_pct": 0.5,
            "min_net_expected_pct": 0.15,
        },
        "NORMAL": {
            "min_target_move_pct": 0.40,
            "max_stop_loss_pct": 0.7,
            "min_net_expected_pct": 0.30,
        },
        "STRONG": {
            "min_target_move_pct": 0.60,
            "max_stop_loss_pct": 0.9,
            "min_net_expected_pct": 0.50,
        },
    }
    return tiers.get(tier.upper(), tiers["PROBE"])


def is_take_profit_allowed(unrealized_pnl_pct: float) -> bool:
    return unrealized_pnl_pct >= config.TAKE_PROFIT_PCT_MIN


def is_trailing_allowed(unrealized_pnl_pct: float) -> bool:
    return unrealized_pnl_pct >= trailing_activate_pct()


def trailing_activate_pct() -> float:
    return max(
        config.TRAILING_ACTIVATE_PNL_PCT,
        round_trip_cost_pct_points() * 3.0,
    )


def trailing_distance_pct() -> float:
    return max(
        config.TRAILING_DISTANCE_PCT,
        round_trip_cost_pct_points() * 2.0,
    )


def stop_loss_min_pct() -> float:
    return config.STOP_LOSS_PCT_MIN


def stop_too_tight(stop_loss_pct: float) -> bool:
    return _to_pct_points(stop_loss_pct) < round_trip_cost_pct_points() * 2.0


def _to_pct_points(value: float) -> float:
    """Accept fraction (0.002) or percent points (0.2)."""
    if value <= 0:
        return 0.0
    if value < 0.05:
        return value * 100.0
    return value
