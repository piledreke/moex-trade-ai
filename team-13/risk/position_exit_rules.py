"""Deterministic position exit rules (commission-aware + aggressive intraday)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any

import config
from risk import trading_economics as te

MSK = timezone(timedelta(hours=3))


@dataclass
class ExitRuleResult:
    suggested_action: str  # HOLD, TRIM, EXIT, COVER, TRIM_SHORT
    quantity_pct: float  # 0-100 for trims
    reason: str
    urgency: str = "MEDIUM"


def _pnl_pct(pos: dict, price: float) -> float:
    qty = int(pos.get("quantity", 0) or 0)
    if qty <= 0 or price <= 0:
        return 0.0
    avg = float(pos.get("avg_price", 0) or 0)
    if avg <= 0:
        return 0.0
    from portfolio_state import is_short_position

    if is_short_position(pos):
        return (avg - price) / avg * 100.0
    return (price - avg) / avg * 100.0


def _stop_threshold(side: str) -> float:
    cap = (
        config.STOP_LOSS_PCT_MAX_SHORT
        if side == "SHORT"
        else config.STOP_LOSS_PCT_MAX_LONG
    )
    return max(te.stop_loss_min_pct(), cap)


def _time_stop_minutes(is_strong: bool = False) -> int:
    if is_strong and (config.AGGRESSIVE_TIGHT_STOPS or config.ENABLE_AGGRESSIVE_INTRADAY):
        return config.TIME_STOP_MINUTES_STRONG
    return config.TIME_STOP_MINUTES_DEFAULT


def evaluate_position_exit(
    pos: dict,
    *,
    secid: str,
    price: float,
    opened_at: datetime | None = None,
    microstructure_weak: bool = False,
    flow_reversing: bool = False,
    is_strong_size: bool = False,
) -> ExitRuleResult | None:
    """Return exit suggestion or None to defer to LLM/HOLD."""
    from portfolio_state import is_short_position

    qty = int(pos.get("quantity", 0) or 0)
    if qty <= 0 or price <= 0:
        return None

    side = "SHORT" if is_short_position(pos) else "LONG"
    pnl = _pnl_pct(pos, price)
    stop = _stop_threshold(side)
    trim_action = "TRIM_SHORT" if side == "SHORT" else "TRIM"
    aggressive = config.AGGRESSIVE_DETERMINISTIC_EXITS or config.ENABLE_AGGRESSIVE_INTRADAY

    if pnl <= -stop:
        action = "COVER" if side == "SHORT" else "EXIT"
        return ExitRuleResult(
            suggested_action=action,
            quantity_pct=100.0,
            reason=f"Stop loss {pnl:.2f}% <= -{stop:.2f}% (min {te.stop_loss_min_pct():.2f}%)",
            urgency="HIGH",
        )

    if opened_at:
        age_min = (datetime.now(MSK) - opened_at).total_seconds() / 60.0
        if age_min >= _time_stop_minutes(is_strong_size):
            flat = config.TIME_STOP_FLAT_PNL_PCT
            if pnl < 0:
                action = "COVER" if side == "SHORT" else "EXIT"
                return ExitRuleResult(
                    suggested_action=action,
                    quantity_pct=100.0,
                    reason=(
                        f"Time stop {age_min:.0f}m with loss {pnl:.2f}% "
                        f"(net after commission risk)"
                    ),
                    urgency="HIGH",
                )
            if pnl < flat:
                return ExitRuleResult(
                    suggested_action=trim_action,
                    quantity_pct=50.0,
                    reason=(
                        f"Time stop {age_min:.0f}m: PnL {pnl:.2f}% < {flat:.2f}% "
                        f"— trim before commission eats edge"
                    ),
                    urgency="MEDIUM",
                )

    if aggressive and pnl <= config.EXIT_HARD_LOSS_PCT and not flow_reversing:
        action = "COVER" if side == "SHORT" else "EXIT"
        return ExitRuleResult(
            suggested_action=action,
            quantity_pct=100.0,
            reason=f"Hard loss exit {pnl:.2f}% without reversal confirmation",
            urgency="HIGH",
        )

    if aggressive and (microstructure_weak or flow_reversing):
        if te.is_take_profit_allowed(pnl) or pnl < 0:
            return ExitRuleResult(
                suggested_action=trim_action,
                quantity_pct=50.0,
                reason="Microstructure weakened — trim 50%",
                urgency="MEDIUM",
            )
        return ExitRuleResult(
            suggested_action="HOLD",
            quantity_pct=0.0,
            reason=(
                f"Flow weak but PnL {pnl:.2f}% < take-profit min "
                f"{config.TAKE_PROFIT_PCT_MIN:.2f}% (net after commission)"
            ),
            urgency="LOW",
        )

    trim_pnl = max(
        config.EXIT_TRIM_ON_FLOW_REVERSAL_PNL_PCT,
        config.TAKE_PROFIT_PCT_MIN,
    )
    if flow_reversing and pnl >= trim_pnl:
        return ExitRuleResult(
            suggested_action=trim_action,
            quantity_pct=50.0,
            reason=f"PnL {pnl:.2f}% with flow reversal — trim 50% (net-viable)",
            urgency="MEDIUM",
        )

    if flow_reversing and pnl > 0 and not te.is_take_profit_allowed(pnl):
        return ExitRuleResult(
            suggested_action="HOLD",
            quantity_pct=0.0,
            reason=(
                f"Reversal but PnL {pnl:.2f}% < min take-profit "
                f"{config.TAKE_PROFIT_PCT_MIN:.2f}% after commission"
            ),
            urgency="LOW",
        )

    trail_activate = te.trailing_activate_pct()
    if te.is_trailing_allowed(pnl) and pnl >= trail_activate:
        return ExitRuleResult(
            suggested_action=trim_action,
            quantity_pct=30.0,
            reason=(
                f"Trailing zone: PnL {pnl:.2f}% >= {trail_activate:.2f}% "
                f"(net after {te.round_trip_cost_pct_points():.2f}% round-trip)"
            ),
            urgency="LOW",
        )

    if aggressive and pnl >= config.FORCED_RECHECK_PNL_PCT_UP:
        return ExitRuleResult(
            suggested_action="HOLD",
            quantity_pct=0.0,
            reason=f"Profit {pnl:.2f}% — hold with active trailing",
            urgency="LOW",
        )

    if aggressive and pnl <= config.FORCED_RECHECK_PNL_PCT_DOWN:
        return ExitRuleResult(
            suggested_action=trim_action,
            quantity_pct=50.0,
            reason=f"Adverse move {pnl:.2f}% — defensive trim",
            urgency="HIGH",
        )

    return None


def check_chase_entry(dossier_features: dict[str, Any]) -> tuple[bool, str]:
    """Block entries after large 5m move without pullback."""
    move = float(dossier_features.get("return_5m_pct", 0) or 0)
    limit = config.CHASE_MAX_MOVE_PCT_5M
    if abs(move) > limit:
        return False, f"Chase blocked: 5m move {move:.2f}% > {limit:.2f}%"
    return True, "OK"
