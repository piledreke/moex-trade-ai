"""Backtest policy: exits, portfolio constraints, regime tuning (env-driven)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, time
from typing import Optional

MSK_OFFSET_HOURS = 3


def _env_float(key: str, default: float) -> float:
    raw = os.environ.get(key)
    if raw is None or raw == "":
        return default
    return float(raw)


def _env_int(key: str, default: int) -> int:
    raw = os.environ.get(key)
    if raw is None or raw == "":
        return default
    return int(raw)


def _env_bool(key: str, default: bool) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_hhmm(key: str, default: str) -> time:
    raw = os.environ.get(key, default)
    parts = raw.strip().split(":")
    return time(int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)


@dataclass(frozen=True)
class ExitParams:
    take_profit_pct: float
    stop_loss_pct: float
    max_bars_hold: int
    breakeven_after_pct: float
    trailing_stop_pct: float
    trail_arm_after_pct: float


@dataclass
class ExitPolicy:
    """Score-tier exits: tighter for weak entries, wider for strong."""

    default: ExitParams
    mid: ExitParams
    strong: ExitParams
    mid_score_floor: float = 48.0
    strong_score_floor: float = 55.0

    def for_score(self, score: float) -> ExitParams:
        if score >= self.strong_score_floor:
            return self.strong
        if score >= self.mid_score_floor:
            return self.mid
        return self.default

    @classmethod
    def from_env(cls) -> "ExitPolicy":
        return cls(
            default=ExitParams(
                take_profit_pct=_env_float("BT_EXIT_TP_PCT", 1.0),
                stop_loss_pct=_env_float("BT_EXIT_SL_PCT", 1.0),
                max_bars_hold=_env_int("BT_EXIT_MAX_BARS", 10),
                breakeven_after_pct=_env_float("BT_EXIT_BE_ARM_PCT", 0.4),
                trailing_stop_pct=_env_float("BT_EXIT_TRAIL_PCT", 0.5),
                trail_arm_after_pct=_env_float("BT_EXIT_TRAIL_ARM_PCT", 0.6),
            ),
            mid=ExitParams(
                take_profit_pct=_env_float("BT_EXIT_TP_MID_PCT", 1.2),
                stop_loss_pct=_env_float("BT_EXIT_SL_MID_PCT", 1.0),
                max_bars_hold=_env_int("BT_EXIT_MAX_BARS_MID", 12),
                breakeven_after_pct=_env_float("BT_EXIT_BE_ARM_PCT", 0.45),
                trailing_stop_pct=_env_float("BT_EXIT_TRAIL_PCT", 0.55),
                trail_arm_after_pct=_env_float("BT_EXIT_TRAIL_ARM_PCT", 0.65),
            ),
            strong=ExitParams(
                take_profit_pct=_env_float("BT_EXIT_TP_STRONG_PCT", 1.5),
                stop_loss_pct=_env_float("BT_EXIT_SL_STRONG_PCT", 1.2),
                max_bars_hold=_env_int("BT_EXIT_MAX_BARS_STRONG", 14),
                breakeven_after_pct=_env_float("BT_EXIT_BE_ARM_PCT", 0.5),
                trailing_stop_pct=_env_float("BT_EXIT_TRAIL_PCT", 0.6),
                trail_arm_after_pct=_env_float("BT_EXIT_TRAIL_ARM_PCT", 0.7),
            ),
            mid_score_floor=_env_float("BT_EXIT_MID_SCORE", 48.0),
            strong_score_floor=_env_float("BT_EXIT_STRONG_SCORE", 55.0),
        )


@dataclass
class PortfolioConstraints:
    entry_window_start: time
    entry_window_end: time
    entry_blackout_end: time
    buy_cooldown_bars: int
    max_new_entries_per_day: int
    max_open_positions: int
    bar_minutes: int = 10

    def in_entry_window(self, ts: datetime) -> bool:
        t = ts.time()
        if t < self.entry_blackout_end and t >= time(10, 0):
            return False
        return self.entry_window_start <= t <= self.entry_window_end

    def cooldown_bars_ok(self, last_entry_ts: Optional[datetime], current_ts: datetime) -> bool:
        if last_entry_ts is None:
            return True
        delta_min = (current_ts - last_entry_ts).total_seconds() / 60.0
        return delta_min >= self.buy_cooldown_bars * self.bar_minutes

    @classmethod
    def from_env(cls) -> "PortfolioConstraints":
        return cls(
            entry_window_start=_parse_hhmm("BT_ENTRY_START", "11:30"),
            entry_window_end=_parse_hhmm("BT_ENTRY_END", "22:00"),
            entry_blackout_end=_parse_hhmm("BT_ENTRY_BLACKOUT_END", "11:30"),
            buy_cooldown_bars=_env_int("BT_BUY_COOLDOWN_BARS", 3),
            max_new_entries_per_day=_env_int("BT_MAX_NEW_ENTRIES_PER_DAY", 3),
            max_open_positions=_env_int("MAX_OPEN_POSITIONS", 8),
            bar_minutes=_env_int("BT_BAR_MINUTES", 10),
        )


@dataclass
class RegimePolicy:
    enabled: bool
    score_bonus_bear: float
    min_trend_bear: float
    breadth_bear_pct: float
    block_new_longs_bear: bool
    ema_lookback_days: int

    @classmethod
    def from_env(cls) -> "RegimePolicy":
        return cls(
            enabled=_env_bool("BT_REGIME_ENABLED", True),
            score_bonus_bear=_env_float("BT_REGIME_SCORE_BONUS", 5.0),
            min_trend_bear=_env_float("BT_REGIME_MIN_TREND", 14.0),
            breadth_bear_pct=_env_float("BT_REGIME_BREADTH_BEAR", 0.60),
            block_new_longs_bear=_env_bool("BT_REGIME_BLOCK_LONGS", False),
            ema_lookback_days=_env_int("BT_REGIME_EMA_DAYS", 21),
        )


@dataclass
class BacktestPolicy:
    exit: ExitPolicy
    portfolio: PortfolioConstraints
    regime: RegimePolicy
    use_algopack_features: bool
    min_score_floor: float

    @classmethod
    def from_env(cls) -> "BacktestPolicy":
        return cls(
            exit=ExitPolicy.from_env(),
            portfolio=PortfolioConstraints.from_env(),
            regime=RegimePolicy.from_env(),
            use_algopack_features=_env_bool("BT_USE_ALGOPACK_FEATURES", True),
            min_score_floor=_env_float(
                "MIN_BUY_SCORE_FOR_TECH_ONLY",
                _env_float("BUY_SCORE_THRESHOLD", 50.0),
            ),
        )
