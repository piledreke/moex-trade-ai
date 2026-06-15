"""Tests for backtest exit policy and regime calculator."""

from __future__ import annotations

from datetime import date, datetime, time, timezone

import pandas as pd

from app.backtest import Backtester, OpenPosition, Trade
from app.strategy.backtest_policy import ExitParams, ExitPolicy
from app.strategy.regime import MarketRegimeCalculator

MSK = timezone.utc


def test_exit_policy_tiers():
    policy = ExitPolicy(
        default=ExitParams(1.0, 1.0, 10, 0.4, 0.5, 0.6),
        mid=ExitParams(1.2, 1.0, 12, 0.45, 0.55, 0.65),
        strong=ExitParams(1.5, 1.2, 14, 0.5, 0.6, 0.7),
        mid_score_floor=48.0,
        strong_score_floor=55.0,
    )
    assert policy.for_score(42).max_bars_hold == 10
    assert policy.for_score(50).take_profit_pct == 1.2
    assert policy.for_score(60).take_profit_pct == 1.5


def test_trailing_stop_triggers():
    trade = Trade(secid="SBER", entry_time=datetime.now(MSK), entry_price=100.0)
    pos = OpenPosition(trade=trade, entry_bar_ts=datetime.now(MSK))
    params = ExitParams(
        take_profit_pct=5.0,
        stop_loss_pct=2.0,
        max_bars_hold=50,
        breakeven_after_pct=0.4,
        trailing_stop_pct=0.5,
        trail_arm_after_pct=0.6,
    )
    Backtester._check_exit(pos, 101.0, 5, params)
    reason, ret = Backtester._check_exit(pos, 100.4, 6, params)
    assert reason == "trailing_stop"
    assert 0 < ret < 0.5


def test_regime_bear_on_synthetic_decline():
    days = pd.date_range("2026-04-01", periods=25, freq="D")
    frames = {}
    for secid in ("AAA", "BBB", "CCC"):
        rows = []
        price = 100.0
        for d in days:
            price *= 0.99
            rows.append(
                {
                    "begin": datetime.combine(d.date(), time(12, 0)),
                    "close": price,
                    "open": price,
                    "volume": 1000,
                }
            )
        frames[secid] = pd.DataFrame(rows)
    calc = MarketRegimeCalculator(frames, breadth_bear_pct=0.5)
    reg = calc.regime_for_day(date(2026, 4, 25))
    assert reg.label == "bear"
    assert reg.score_threshold_bonus > 0
