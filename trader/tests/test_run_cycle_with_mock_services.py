from unittest.mock import MagicMock, patch

from main import MoexTradeBot


@patch("main.is_trading_time", return_value=True)
def test_run_cycle_smoke(_mock_time, tmp_path, monkeypatch):
    monkeypatch.setattr("config.LEDGER_DB_PATH", str(tmp_path / "main.sqlite3"))
    monkeypatch.setattr("config.DRY_RUN", True)
    bot = MoexTradeBot()
    bot.news_client.get_all_signals = MagicMock(return_value={})
    bot.tech_client.get_recommendations = MagicMock(return_value={})
    bot.arena.get_cash_balance = MagicMock(return_value=1_000_000)
    bot.arena.get_positions = MagicMock(return_value=[])
    bot.arena.get_trades = MagicMock(return_value=[])
    bot.market.get_all_prices = MagicMock(
        return_value={"SBER": {"LAST": 250.0}}
    )
    bot.run_cycle()
