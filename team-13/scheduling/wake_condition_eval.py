"""Evaluate WakeCondition against live features (no LLM)."""

from __future__ import annotations

from typing import Any

from agents.contracts import WakeCondition


def evaluate_wake_condition(
    condition: WakeCondition,
    *,
    price: float | None,
    features: dict[str, Any],
    pnl_pct: float | None = None,
) -> tuple[bool, str]:
    ct = condition.condition_type
    if ct == "PRICE_BAND":
        if price is None or condition.price_from is None or condition.price_to is None:
            return False, ""
        lo, hi = min(condition.price_from, condition.price_to), max(
            condition.price_from, condition.price_to
        )
        if lo <= price <= hi:
            return True, f"Price {price:.2f} in band {lo:.2f}-{hi:.2f}"
        return False, ""

    if ct == "PRICE_BREAKOUT_ABOVE":
        if price is not None and condition.trigger_above is not None:
            if price >= condition.trigger_above:
                return True, f"Breakout above {condition.trigger_above:.2f}"
        return False, ""

    if ct == "PRICE_BREAKDOWN_BELOW":
        if price is not None and condition.trigger_below is not None:
            if price <= condition.trigger_below:
                return True, f"Breakdown below {condition.trigger_below:.2f}"
        return False, ""

    if ct == "VOLUME_SPIKE":
        vz = features.get("volume_zscore")
        thr = condition.volume_zscore_min or 1.5
        if vz is not None and abs(float(vz)) >= thr:
            return True, f"Volume z={float(vz):.1f}"
        return False, ""

    if ct == "VWAP_LOST":
        dist = features.get("distance_to_vwap_pct")
        if dist is not None and float(dist) < -0.2:
            return True, "Below VWAP"
        return False, ""

    if ct == "VWAP_RECLAIMED":
        dist = features.get("distance_to_vwap_pct")
        if dist is not None and float(dist) > 0:
            return True, "Reclaimed VWAP"
        return False, ""

    if ct == "FLOW_REVERSAL":
        disb = features.get("disb") or features.get("buy_volume_ratio")
        if disb is not None and abs(float(disb)) > 0.1:
            return True, f"Flow shift disb={float(disb):.2f}"
        return False, ""

    if ct == "POSITION_PNL_ZONE" and pnl_pct is not None:
        if condition.pnl_pct_above is not None and pnl_pct >= condition.pnl_pct_above:
            return True, f"PnL {pnl_pct:.2%} above {condition.pnl_pct_above:.2%}"
        if condition.pnl_pct_below is not None and pnl_pct <= condition.pnl_pct_below:
            return True, f"PnL {pnl_pct:.2%} below {condition.pnl_pct_below:.2%}"
        return False, ""

    if ct == "TIME_RECHECK":
        return True, "Scheduled recheck"

    return False, ""


def evaluate_trailing_protection(
    *,
    pnl_pct: float,
    activate_above_pnl_pct: float,
    trail_distance_pct: float,
    peak_pnl_pct: float,
) -> tuple[bool, str]:
    if pnl_pct < activate_above_pnl_pct:
        return False, ""
    if peak_pnl_pct - pnl_pct >= trail_distance_pct:
        return True, f"Trailing: peak {peak_pnl_pct:.2%} now {pnl_pct:.2%}"
    return False, ""
