from datetime import datetime, timezone
from unittest.mock import MagicMock

import config
from orchestration.decision_engine import DecisionEngine
from risk.cooldown import CooldownManager
from risk.risk_governor import RiskGovernor
from risk.trade_budget import TradeBudget
from storage.ledger import Ledger


def test_buy_candidate_requires_positive_news(tmp_path):
    tech = MagicMock()
    tech.buy_check.return_value = {
        "recommended_action": "BUY",
        "allow_action": True,
        "confidence": 0.8,
        "recommended_cash_rub": 25000,
        "technical_score": 70,
    }
    tech.exit_check.return_value = {"recommended_action": "HOLD_POSITION", "allow_action": False}
    tech.get_recommendations.return_value = {}
    tech.health.return_value = {"status": "ok"}

    ledger = Ledger(str(tmp_path / "d.sqlite3"))
    engine = DecisionEngine(
        tech, RiskGovernor(TradeBudget(0)), CooldownManager(ledger), TradeBudget(0)
    )
    state = {
        "cash_rub": 500_000,
        "equity_rub": 1_000_000,
        "positions_value_rub": 500_000,
        "positions": {},
    }
    news = [
        {
            "ticker": "SBER",
            "signal": "POSITIVE",
            "confidence": 0.7,
            "weighted_sentiment": 0.5,
            "posts_count": 2,
            "max_importance": 0.8,
            "latest_post_at": datetime.now(timezone.utc).isoformat(),
        }
    ]
    cands = engine.build_candidates(state, news, {"SBER": 250.0})
    assert any(c.ticker == "SBER" and c.action == "BUY" for c in cands)
