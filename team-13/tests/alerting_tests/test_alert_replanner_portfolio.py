"""AlertReplanner portfolio sync tests."""

from __future__ import annotations

from unittest.mock import MagicMock

import config
from alerting.alert_replanner import AlertReplanner


def test_replanner_syncs_arena_positions():
    arena = MagicMock()
    arena.get_cash_balance.return_value = 750_000.0
    arena.get_positions.return_value = [
        {"secid": "SBER", "position": 100, "average_price": 250.0, "bot": "test"},
    ]
    market = MagicMock()
    market.get_all_prices.return_value = {"SBER": {"LAST": 260.0}}

    repl = AlertReplanner(store=MagicMock(), bus=MagicMock(), market=market, arena=arena)
    ps = repl._default_portfolio_state()

    assert ps["cash_rub"] == 750_000.0
    assert "SBER" in ps["positions"]
    assert ps["positions"]["SBER"]["quantity"] == 100
    assert ps["equity_rub"] > ps["cash_rub"]


def test_replanner_fallback_when_arena_fails():
    arena = MagicMock()
    arena.get_cash_balance.side_effect = RuntimeError("offline")
    market = MagicMock()
    market.get_all_prices.return_value = {"SBER": {"LAST": 260.0}}

    repl = AlertReplanner(store=MagicMock(), bus=MagicMock(), market=market, arena=arena)
    ps = repl._default_portfolio_state()

    assert ps["cash_rub"] == float(config.INITIAL_CAPITAL)
    assert ps["positions"] == {}
