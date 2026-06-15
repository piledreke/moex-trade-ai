"""Price corridor helpers for alert zones."""

from __future__ import annotations

import config


def compute_corridor_tolerance(
    price: float,
    *,
    spread_bps: float | None = None,
    atr: float | None = None,
    min_step: float = 0.01,
) -> float:
    """Minimum half-width for a practical price corridor."""
    if price <= 0:
        return 0.5
    spread_abs = (spread_bps or 10.0) / 10_000.0 * price * 2
    atr_component = (atr or price * 0.002) * 0.15
    step_component = min_step * 3
    if config.ENABLE_AGGRESSIVE_INTRADAY:
        pct_component = price * (config.ALERT_CORRIDOR_PCT_MIN / 100.0)
    else:
        pct_component = price * 0.0015
    tol = max(spread_abs, atr_component, step_component, pct_component)
    if config.ENABLE_AGGRESSIVE_INTRADAY and price > 0:
        max_half = price * (config.ALERT_CORRIDOR_PCT_MAX / 100.0)
        tol = min(tol, max_half)
    return tol


def compute_corridor(
    center: float,
    *,
    spread_bps: float | None = None,
    atr: float | None = None,
    min_step: float = 0.01,
    width_pct: float = 0.002,
) -> tuple[float, float]:
    """Return (price_from, price_to) around center."""
    tol = max(
        compute_corridor_tolerance(center, spread_bps=spread_bps, atr=atr, min_step=min_step),
        center * width_pct,
    )
    return round(center - tol, 2), round(center + tol, 2)


def ensure_min_corridor_width(
    price_from: float | None,
    price_to: float | None,
    reference_price: float,
    *,
    spread_bps: float | None = None,
    atr: float | None = None,
) -> tuple[float, float]:
    """Expand corridor if LLM output is too narrow."""
    if price_from is None or price_to is None:
        return compute_corridor(reference_price, spread_bps=spread_bps, atr=atr)
    if price_from > price_to:
        price_from, price_to = price_to, price_from
    center = (price_from + price_to) / 2
    min_tol = compute_corridor_tolerance(center, spread_bps=spread_bps, atr=atr)
    if (price_to - price_from) / 2 < min_tol * 0.5:
        return compute_corridor(center, spread_bps=spread_bps, atr=atr)
    return round(price_from, 2), round(price_to, 2)
