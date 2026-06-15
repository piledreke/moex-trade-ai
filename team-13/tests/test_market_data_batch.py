"""MOEX ISS batch price fetch."""

from unittest.mock import MagicMock, patch

import config
from market_data import MarketDataProvider


def test_get_all_prices_uses_single_batch_request(monkeypatch):
    monkeypatch.setattr(config, "MOEX_ISS_BATCH_PRICES", True)
    monkeypatch.setattr(config, "TICKERS", ["SBER", "LKOH"])
    provider = MarketDataProvider()
    batch = {
        "SBER": {"SECID": "SBER", "LAST": 250.0},
        "LKOH": {"SECID": "LKOH", "LAST": 7000.0},
    }
    provider._fetch_board_marketdata_batch = MagicMock(return_value=batch)  # type: ignore[method-assign]
    prices = provider.get_all_prices(["SBER"])
    assert prices["SBER"]["LAST"] == 250.0
    provider._fetch_board_marketdata_batch.assert_called_once()


def test_circuit_uses_stale_batch_on_failure(monkeypatch):
    monkeypatch.setattr(config, "MOEX_ISS_BATCH_PRICES", True)
    monkeypatch.setattr(config, "TICKERS", ["SBER"])
    provider = MarketDataProvider()
    provider._batch_cache = (0.0, {"SBER": {"SECID": "SBER", "LAST": 251.0}})
    provider._circuit_open_until = 9999999999.0
    with patch.object(provider, "_fetch_board_marketdata_batch") as fetch:
        out = provider.get_all_prices()
        fetch.assert_not_called()
    assert out["SBER"]["LAST"] == 251.0
