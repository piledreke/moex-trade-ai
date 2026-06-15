"""Tests for startup universe ALGOPACK lookback backfill."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from app.ingestion.scheduler import IngestionService
def _insert_tradestats(repo, secid: str, n: int, start: datetime) -> None:
    rows = []
    for i in range(n):
        ts = start + timedelta(minutes=5 * i)
        rows.append(
            {
                "secid": secid,
                "tradedate": ts.date().isoformat(),
                "tradetime": ts.strftime("%H:%M:%S"),
                "ts": ts,
                "vol": 1.0,
                "val": 1.0,
                "trades": 1,
            }
        )
    repo.save_tradestats(rows)


def test_ensure_universe_lookback_skips_when_enough_bars(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOEX_ALGOPACK_TOKEN", "test-token")
    monkeypatch.setenv("UNIVERSE", "SBER,GAZP")
    monkeypatch.setenv("UNIVERSE_LOOKBACK_DAYS", "2")
    monkeypatch.setenv("UNIVERSE_LOOKBACK_MIN_BARS", "10")
    from app.config import reload_settings

    reload_settings()

    start = datetime(2026, 5, 19, 10, 0, 0)
    _insert_tradestats(repo, "SBER", 15, start)
    _insert_tradestats(repo, "GAZP", 15, start)

    client = MagicMock()
    client.has_token = True
    service = IngestionService(repo=repo, client=client)

    with patch("app.ingestion.scheduler.Backfiller") as mock_bf:
        service.ensure_universe_lookback()
        mock_bf.assert_not_called()


def test_ensure_universe_lookback_runs_for_sparse_tickers(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOEX_ALGOPACK_TOKEN", "test-token")
    monkeypatch.setenv("UNIVERSE", "SBER,GAZP")
    monkeypatch.setenv("UNIVERSE_LOOKBACK_DAYS", "2")
    monkeypatch.setenv("UNIVERSE_LOOKBACK_MIN_BARS", "60")
    from app.config import reload_settings

    reload_settings()

    _insert_tradestats(repo, "SBER", 5, datetime(2026, 5, 19, 10, 0, 0))

    client = MagicMock()
    client.has_token = True
    service = IngestionService(repo=repo, client=client)

    mock_instance = MagicMock()
    mock_instance.backfill_tickers.return_value = {"SBER": {"tradestats": 100}, "GAZP": {"tradestats": 80}}

    with patch("app.ingestion.scheduler.Backfiller", return_value=mock_instance) as mock_bf:
        service.ensure_universe_lookback()
        mock_bf.assert_called_once()
        mock_instance.backfill_tickers.assert_called_once()
        tickers, kwargs = mock_instance.backfill_tickers.call_args
        assert set(tickers[0]) == {"SBER", "GAZP"}
        assert kwargs["days"] == 2


def test_ensure_universe_lookback_disabled_when_days_zero(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOEX_ALGOPACK_TOKEN", "test-token")
    monkeypatch.setenv("UNIVERSE_LOOKBACK_DAYS", "0")
    from app.config import reload_settings

    reload_settings()

    client = MagicMock()
    client.has_token = True
    service = IngestionService(repo=repo, client=client)

    with patch("app.ingestion.scheduler.Backfiller") as mock_bf:
        service.ensure_universe_lookback()
        mock_bf.assert_not_called()
