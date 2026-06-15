"""Candle DB preflight bootstrap tests."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from app.ingestion.candle_preflight import (
    assess_coverage,
    intervals_needing_refresh,
    read_preflight_status,
    run_preflight,
)
from app.ingestion.scheduler import IngestionService


def _insert_candles(repo, secid: str, interval_min: int, n: int) -> None:
    start = datetime(2026, 5, 1, 10, 0, 0)
    rows = []
    step = timedelta(minutes=interval_min if interval_min < 60 else 60)
    for i in range(n):
        begin = start + step * i
        rows.append(
            {
                "secid": secid,
                "begin": begin,
                "end": begin + step,
                "interval_min": interval_min,
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "volume": 1000.0,
            }
        )
    repo.save_intraday_candles(rows)


def _insert_tradestats(repo, secid: str, n: int) -> None:
    start = datetime(2026, 5, 19, 10, 0, 0)
    rows = []
    for i in range(n):
        ts = start + timedelta(minutes=5 * i)
        rows.append(
            {
                "secid": secid,
                "tradedate": ts.date().isoformat(),
                "tradetime": ts.strftime("%H:%M:%S"),
                "ts": ts,
                "pr_close": 100.0,
                "vol": 1.0,
                "val": 1.0,
                "trades": 1,
            }
        )
    repo.save_tradestats(rows)


def test_assess_coverage_flags_shortfall(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UNIVERSE", "SBER")
    monkeypatch.setenv("AGENT_BARS_BY_TIMEFRAME", "5m:48,10m:78,1h:120,1d:30")
    monkeypatch.setenv("CANDLE_INTERVALS", "1,10,60,24")
    from app.config import reload_settings

    reload_settings()

    _insert_tradestats(repo, "SBER", 10)
    _insert_candles(repo, "SBER", 10, 20)
    _insert_candles(repo, "SBER", 60, 50)
    _insert_candles(repo, "SBER", 24, 10)

    report = assess_coverage(repo)
    assert report.ok is False
    assert "SBER" in report.shortfalls
    assert "5m" in report.shortfalls["SBER"]
    assert "10m" in report.shortfalls["SBER"]


def test_run_preflight_skip_persists_ok(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CANDLE_PREFLIGHT_SKIP", "true")
    from app.config import reload_settings

    reload_settings()
    client = MagicMock()
    result = run_preflight(repo, client)
    assert result.ok is True
    assert result.skipped is True
    status = read_preflight_status(repo)
    assert status["ok"] is True


def test_run_preflight_bootstraps_sparse(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UNIVERSE", "SBER")
    monkeypatch.setenv("AGENT_BARS_BY_TIMEFRAME", "10m:78,1h:120,1d:30")
    monkeypatch.setenv("CANDLE_INTERVALS", "10,60,24")
    monkeypatch.setenv("CANDLE_BACKFILL_TRADING_DAYS", "5")
    from app.config import reload_settings

    reload_settings()

    client = MagicMock()
    client.has_token = False
    mock_bf = MagicMock()
    mock_bf._date_range.return_value = (
        datetime(2026, 5, 1).date(),
        datetime(2026, 5, 20).date(),
    )
    mock_bf.backfill_candle_intervals.return_value = {10: 80, 60: 120, 24: 30}

    with patch("app.ingestion.candle_preflight.Backfiller", return_value=mock_bf):
        result = run_preflight(repo, client, timeout_sec=30)

    assert mock_bf.backfill_candle_intervals.called
    assert read_preflight_status(repo)["ok"] == result.ok


def test_intervals_needing_refresh_excludes_1m(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UNIVERSE", "SBER")
    monkeypatch.setenv("AGENT_BARS_BY_TIMEFRAME", "1m:100,10m:78")
    monkeypatch.setenv("CANDLE_INTERVALS", "1,10")
    from app.config import reload_settings

    reload_settings()
    _insert_candles(repo, "SBER", 1, 5)
    _insert_candles(repo, "SBER", 10, 5)

    slow = intervals_needing_refresh(repo)
    assert 1 not in slow
    assert 10 in slow


def test_scheduler_fast_intervals_only_1m(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CANDLE_INTERVALS", "1,10,60,24")
    from app.config import reload_settings

    reload_settings()
    service = IngestionService(repo=repo, client=MagicMock())
    assert service._fast_candle_intervals() == [1]


def test_size_retention_trims_1m(repo, monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("CANDLE_DB_MAX_BYTES", "1")
    _insert_candles(repo, "SBER", 1, 20)
    removed = repo.apply_fast_data_size_retention(max_bytes=1)
    assert removed["candles_1m"] > 0
    assert repo.count_candles_interval("SBER", 1) < 20
