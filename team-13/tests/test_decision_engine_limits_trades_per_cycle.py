from datetime import datetime, timezone
from unittest.mock import MagicMock

import config
from orchestration.decision_engine import DecisionEngine
from risk.cooldown import CooldownManager
from risk.risk_governor import RiskGovernor
from risk.trade_budget import TradeBudget
from storage.ledger import Ledger


def test_max_trades_per_cycle(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MAX_TRADES_PER_CYCLE", 2)
    tech = MagicMock()
    tech.get_recommendations.return_value = {}
    tech.health.return_value = {"status": "ok"}
    tech.buy_check.return_value = {
        "recommended_action": "BUY",
        "allow_action": True,
        "confidence": 0.8,
        "recommended_cash_rub": 20_000,
        "technical_score": 80,
    }
    tech.exit_check.return_value = {
        "recommended_action": "TRIM_POSITION",
        "allow_action": True,
        "recommended_sell_quantity": 1,
        "confidence": 0.7,
        "technical_score": 50,
    }
    ledger = Ledger(str(tmp_path / "lim.sqlite3"))
    engine = DecisionEngine(
        tech, RiskGovernor(TradeBudget(0)), CooldownManager(ledger), TradeBudget(0), ledger
    )
    state = {
        "cash_rub": 800_000,
        "equity_rub": 1_000_000,
        "positions_value_rub": 200_000,
        "positions": {
            "SBER": {"quantity": 10, "avg_price": 250},
            "GAZP": {"quantity": 20, "avg_price": 150},
            "VTBR": {"quantity": 30, "avg_price": 90},
        },
        "prices": {"SBER": 250, "GAZP": 150, "VTBR": 90},
    }
    news = {
        t: {
            "ticker": t,
            "signal": "POSITIVE",
            "confidence": 0.7,
            "weighted_sentiment": 0.5,
            "latest_post_at": datetime.now(timezone.utc).isoformat(),
        }
        for t in ("SBER", "GAZP", "VTBR", "LKOH")
    }
    approved, _ = engine.build_cycle_decisions(
        state, news, {}, {"SBER": 250, "GAZP": 150, "VTBR": 90, "LKOH": 7000}
    )
    assert len(approved) <= 2
