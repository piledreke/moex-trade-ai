"""Supervisor waits for MOEX candle preflight before trading workers."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from runtime.supervisor import Supervisor
from runtime.workers import WorkerSpec, build_workers, get_project_paths


def _workers(tmp_path: Path) -> list[WorkerSpec]:
    trader = tmp_path / "trader"
    news = tmp_path / "news"
    moex = tmp_path / "moex"
    for d in (trader, news, moex):
        d.mkdir()
    import os

    os.environ["TRADER_DIR"] = str(trader)
    os.environ["NEWS_DIR"] = str(news)
    os.environ["MOEX_DIR"] = str(moex)
    os.environ["DATA_DIR"] = str(tmp_path / "data")
    return build_workers(get_project_paths(), "python")


def test_trading_workers_require_preflight_flag(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    workers = _workers(tmp_path)
    by_name = {w.name: w for w in workers}
    assert by_name["trader_worker"].requires_preflight is True
    assert by_name["alert_watcher_worker"].requires_preflight is True
    assert by_name["alert_planner_worker"].requires_preflight is True
    assert by_name["moex_ingest"].requires_preflight is False
    assert by_name["news_worker"].required_for_trader is True


def test_supervisor_starts_trading_workers_when_preflight_ok(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CANDLE_PREFLIGHT_SKIP", raising=False)
    workers = _workers(tmp_path)
    sup = Supervisor(workers)

    health = {
        "status": "ok",
        "db_ok": True,
        "candle_preflight_ok": True,
    }

    with patch.object(sup, "_check_health", return_value=(True, health)):
        with patch.object(sup, "start_worker") as mock_start:
            sup._maybe_start_trading_workers()
            started = [c.args[0].spec.name for c in mock_start.call_args_list]
            assert "trader_worker" in started
            assert "alert_watcher_worker" in started
            assert sup._trading_workers_started is True


def test_supervisor_skip_preflight_starts_immediately(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CANDLE_PREFLIGHT_SKIP", "true")
    workers = _workers(tmp_path)
    sup = Supervisor(workers)

    with patch.object(sup, "_check_health", return_value=(False, None)):
        with patch.object(sup, "start_worker") as mock_start:
            sup._maybe_start_trading_workers()
            assert mock_start.called
            assert sup._trading_workers_started is True
