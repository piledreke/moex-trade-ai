"""Dashboard portfolio payload: live PnL, shorts, day vs initial baselines."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import config
import dashboard as dash


def test_long_position_pnl_and_equity(monkeypatch, tmp_path):
    pf = tmp_path / "portfolio.json"
    pf.write_text(
        json.dumps(
            {
                "positions": {
                    "SBER": {"quantity": 10, "avg_price": 300.0, "direction": "B"},
                },
                "cash_balance": 700_000.0,
                "snapshots": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "PORTFOLIO_FILE", str(pf))
    monkeypatch.setattr(config, "INITIAL_CAPITAL", 1_000_000.0)
    monkeypatch.setattr(dash.ledger, "get_bot_state", lambda _k: "800000")
    monkeypatch.setattr(
        dash.market,
        "get_current_price",
        lambda secid: {"LAST": 310.0},
    )

    out = dash._portfolio_payload(live_prices=True)
    assert out["equity_rub"] == 703_100.0  # 700k + 10*310
    assert out["unrealized_pnl"] == 100.0
    assert out["return_vs_day"] == round(703_100.0 - 800_000.0, 2)
    assert out["return_vs_initial"] == round(703_100.0 - 1_000_000.0, 2)
    assert out["positions"][0]["side"] == "LONG"
    assert out["positions"][0]["pnl"] == 100.0


def test_short_position_pnl_sign(monkeypatch, tmp_path):
    pf = tmp_path / "portfolio.json"
    pf.write_text(
        json.dumps(
            {
                "positions": {
                    "GAZP": {"quantity": 5, "avg_price": 200.0, "direction": "S"},
                },
                "cash_balance": 500_000.0,
                "snapshots": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "PORTFOLIO_FILE", str(pf))
    monkeypatch.setattr(config, "INITIAL_CAPITAL", 1_000_000.0)
    monkeypatch.setattr(dash.ledger, "get_bot_state", lambda _k: None)
    monkeypatch.setattr(
        dash.market,
        "get_current_price",
        lambda secid: {"LAST": 190.0},
    )

    out = dash._portfolio_payload(live_prices=True)
    pos = out["positions"][0]
    assert pos["side"] == "SHORT"
    assert pos["pnl"] == 50.0  # (200-190)*5
    assert pos["value"] == -950.0  # signed MV
    assert out["equity_rub"] == 499_050.0  # 500k - 950


def test_short_not_long_formula_regression(monkeypatch, tmp_path):
    """Short with price above avg must not use (price-avg)*qty like a long."""
    pf = tmp_path / "portfolio.json"
    pf.write_text(
        json.dumps(
            {
                "positions": {
                    "LKOH": {"quantity": 2, "avg_price": 100.0, "direction": "S"},
                },
                "cash_balance": 0.0,
                "snapshots": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "PORTFOLIO_FILE", str(pf))
    monkeypatch.setattr(dash.market, "get_current_price", lambda s: {"LAST": 110.0})

    out = dash._portfolio_payload(live_prices=True)
    assert out["positions"][0]["pnl"] == -20.0
    assert out["positions"][0]["pnl"] != 20.0
