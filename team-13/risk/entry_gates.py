"""Live entry window + market regime gates (mirrors backtest policy)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import config

MSK = timezone(timedelta(hours=3))


def _parse_hhmm(value: str) -> time:
    parts = value.strip().split(":")
    return time(int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)


@dataclass(frozen=True)
class LiveRegime:
    label: str
    allow_new_longs: bool
    score_threshold_bonus: float
    min_trend_score: float
    breadth_below_vwap: float
    avg_technical_score: float


def entry_window_allows(now: Optional[datetime] = None) -> Tuple[bool, str]:
    """Block morning churn (default 10:00–11:30) and entries outside window."""
    if not config.ENTRY_GATES_ENABLED:
        return True, "entry gates disabled"
    now = now or datetime.now(MSK)
    if now.tzinfo is None:
        now = now.replace(tzinfo=MSK)
    else:
        now = now.astimezone(MSK)
    t = now.time()
    blackout_end = _parse_hhmm(config.ENTRY_BLACKOUT_END)
    window_start = _parse_hhmm(config.ENTRY_WINDOW_START)
    window_end = _parse_hhmm(config.ENTRY_WINDOW_END)
    if time(10, 0) <= t < blackout_end:
        return False, f"morning entry blackout until {blackout_end.strftime('%H:%M')}"
    if not (window_start <= t <= window_end):
        return False, (
            f"outside entry window {window_start.strftime('%H:%M')}-"
            f"{window_end.strftime('%H:%M')}"
        )
    return True, "entry window OK"


def compute_live_regime(
    tech_recommendations: Dict[str, Dict[str, Any]],
) -> LiveRegime:
    """Breadth + average score proxy when IMOEX series is not in orchestrator."""
    if not config.MARKET_REGIME_ENABLED:
        return LiveRegime(
            label="off",
            allow_new_longs=True,
            score_threshold_bonus=0.0,
            min_trend_score=0.0,
            breadth_below_vwap=0.0,
            avg_technical_score=50.0,
        )

    scores: list[float] = []
    below = 0
    total_vwap = 0
    for tech in tech_recommendations.values():
        scores.append(float(tech.get("technical_score", 0) or 0))
        breakdown = tech.get("score_breakdown") or {}
        dist = breakdown.get("distance_to_vwap_pct")
        if dist is None:
            feats = tech.get("features") or {}
            dist = feats.get("distance_to_vwap_pct")
        if dist is not None:
            total_vwap += 1
            if float(dist) < 0:
                below += 1

    avg = sum(scores) / len(scores) if scores else 50.0
    breadth = below / total_vwap if total_vwap else 0.0
    bear = avg < config.MARKET_REGIME_AVG_SCORE_BEAR or breadth >= config.MARKET_REGIME_BREADTH_BEAR

    if bear:
        return LiveRegime(
            label="bear",
            allow_new_longs=not config.MARKET_REGIME_BLOCK_LONGS,
            score_threshold_bonus=config.MARKET_REGIME_SCORE_BONUS,
            min_trend_score=config.MARKET_REGIME_MIN_TREND,
            breadth_below_vwap=breadth,
            avg_technical_score=avg,
        )
    return LiveRegime(
        label="bull",
        allow_new_longs=True,
        score_threshold_bonus=0.0,
        min_trend_score=0.0,
        breadth_below_vwap=breadth,
        avg_technical_score=avg,
    )


def effective_min_buy_score(base: float, regime: LiveRegime) -> float:
    return base + regime.score_threshold_bonus


def tech_passes_regime(tech: Dict[str, Any], regime: LiveRegime) -> Tuple[bool, str]:
    if not regime.allow_new_longs:
        return False, f"market regime {regime.label}: new longs blocked"
    if regime.min_trend_score <= 0:
        return True, "OK"
    breakdown = tech.get("score_breakdown") or {}
    trend = float(breakdown.get("trend_score", 0) or 0)
    if trend < regime.min_trend_score:
        return (
            False,
            f"regime {regime.label}: trend_score {trend:.1f} < {regime.min_trend_score}",
        )
    return True, "OK"
