"""Entry window and regime gate tests."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

import config
from risk.entry_gates import compute_live_regime, entry_window_allows

MSK = timezone(timedelta(hours=3))


def test_morning_blackout(monkeypatch):
    monkeypatch.setattr(config, "MARKET_SCHEDULE_ENABLED", False)
    monkeypatch.setattr(config, "ENTRY_GATES_ENABLED", True)
    monkeypatch.setattr(config, "ENTRY_BLACKOUT_END", "11:30")
    monkeypatch.setattr(config, "ENTRY_WINDOW_START", "11:30")
    monkeypatch.setattr(config, "ENTRY_WINDOW_END", "22:00")
    dt = datetime(2026, 4, 1, 10, 15, tzinfo=MSK)
    ok, reason = entry_window_allows(dt)
    assert not ok
    assert "blackout" in reason.lower()


def test_bear_regime_high_breadth(monkeypatch):
    monkeypatch.setattr(config, "MARKET_REGIME_ENABLED", True)
    monkeypatch.setattr(config, "MARKET_REGIME_USE_LLM", False)
    monkeypatch.setattr(config, "MARKET_REGIME_BREADTH_BEAR", 0.5)
    monkeypatch.setattr(config, "MARKET_REGIME_AVG_SCORE_BEAR", 40.0)
    monkeypatch.setattr(config, "MARKET_REGIME_SCORE_BONUS", 5.0)
    tech = {
        "A": {
            "technical_score": 45,
            "score_breakdown": {"distance_to_vwap_pct": -0.5, "trend_score": 10},
        },
        "B": {
            "technical_score": 44,
            "score_breakdown": {"distance_to_vwap_pct": -0.2, "trend_score": 9},
        },
    }
    reg = compute_live_regime(tech)
    assert reg.label == "bear"
    assert reg.score_threshold_bonus > 0
