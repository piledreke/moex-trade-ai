import config
from agents.schemas import DataQualityFlags
from agents.ticker_dossier import should_run_ticker_agent
from unittest.mock import MagicMock


def test_stale_data_quality_flags():
    dq = DataQualityFlags(algopack_stale=True, marketdata_stale=False, overall_ok=False)
    assert not dq.overall_ok
    assert dq.algopack_stale


def test_should_run_on_wake(monkeypatch):
    monkeypatch.setattr(config, "AGENTIC_PREFILTER_ENABLED", True)
    dossier = MagicMock()
    dossier.current_position = {"quantity": 0}
    dossier.wake_trigger_context = "PRICE_ALERT"
    dossier.news_summary = "(пусто)"
    dossier.raw_metrics_compact = MagicMock(latest_alerts=[], volume_zscore=None)
    dossier.timeframe_views = []
    dossier.orderbook_summary = "limited"
    assert should_run_ticker_agent(dossier, has_wake=True) is True
