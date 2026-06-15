import os
from pathlib import Path

from runtime.workers import build_workers, get_project_paths


def test_build_workers_has_six_processes(monkeypatch, tmp_path):
    trader = tmp_path / "trader"
    news = tmp_path / "news"
    moex = tmp_path / "moex"
    trader.mkdir()
    news.mkdir()
    moex.mkdir()
    monkeypatch.setenv("TRADER_DIR", str(trader))
    monkeypatch.setenv("NEWS_DIR", str(news))
    monkeypatch.setenv("MOEX_DIR", str(moex))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))

    paths = get_project_paths()
    workers = build_workers(paths, "python3")
    names = [w.name for w in workers]
    assert "news_worker" in names
    assert "moex_http" in names
    assert "moex_ingest" in names
    assert "trader_worker" in names
    assert "api_worker" in names
    assert len(workers) == 6


def test_per_worker_polza_keys(monkeypatch, tmp_path):
    trader = tmp_path / "trader"
    news = tmp_path / "news"
    moex = tmp_path / "moex"
    for d in (trader, news, moex):
        d.mkdir()
    monkeypatch.setenv("TRADER_DIR", str(trader))
    monkeypatch.setenv("NEWS_DIR", str(news))
    monkeypatch.setenv("MOEX_DIR", str(moex))
    monkeypatch.setenv("POLZA_API_KEY_NEWS", "key-news")
    monkeypatch.setenv("POLZA_API_KEY_MOEX", "key-moex")
    monkeypatch.setenv("POLZA_API_KEY_TRADER", "key-trader")

    workers = build_workers(get_project_paths(), "python")
    by_name = {w.name: w for w in workers}
    assert by_name["news_worker"].env["POLZA_API_KEY"] == "key-news"
    assert by_name["moex_http"].env["POLZA_API_KEY"] == "key-moex"
    assert by_name["moex_http"].env["POLZA_AI_API_KEY"] == "key-moex"
    assert by_name["moex_ingest"].env["ENABLE_HTTP"] == "false"
    assert by_name["trader_worker"].env["POLZA_API_KEY"] == "key-trader"


def test_trader_env_points_to_local_services(monkeypatch, tmp_path):
    trader = tmp_path / "trader"
    news = tmp_path / "news"
    moex = tmp_path / "moex"
    for d in (trader, news, moex):
        d.mkdir()
    monkeypatch.setenv("TRADER_DIR", str(trader))
    monkeypatch.setenv("NEWS_DIR", str(news))
    monkeypatch.setenv("MOEX_DIR", str(moex))

    workers = build_workers(get_project_paths(), "python")
    trader_w = next(w for w in workers if w.name == "trader_worker")
    assert trader_w.env["TELEGRAM_NEWS_BASE_URL"] == "http://127.0.0.1:8090"
    assert trader_w.env["TECH_ADVISOR_BASE_URL"] == "http://127.0.0.1:8080"
