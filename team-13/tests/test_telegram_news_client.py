from unittest.mock import MagicMock, patch

from clients.telegram_news_client import TelegramNewsClient, _aggregate_signals


def test_aggregate_long_signals():
    items = [
        {"ticker": "SBER", "action": "LONG", "confidence": 0.8, "reputation_score": 1.0},
        {"ticker": "SBER", "action": "LONG", "confidence": 0.7, "reputation_score": 1.0},
    ]
    agg = _aggregate_signals(items)
    assert agg["SBER"]["signal"] in ("POSITIVE", "STRONG_POSITIVE")
    assert agg["SBER"]["confidence"] > 0


@patch("clients.telegram_news_client.log")
def test_get_all_signals_fallback_on_error(_mock_log):
    client = TelegramNewsClient("http://127.0.0.1:8090")
    with patch.object(client, "_fetch_recent_raw", side_effect=Exception("down")):
        assert client.get_all_signals() == {}


@patch("clients.telegram_news_client.log")
def test_neutral_signal_on_failure(_mock_log):
    client = TelegramNewsClient("http://127.0.0.1:8090")
    with patch.object(client, "_fetch_recent_raw", side_effect=Exception("down")):
        sig = client.get_signal("SBER")
        assert sig["signal"] == "NEUTRAL"
