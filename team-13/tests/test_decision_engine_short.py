"""Legacy DecisionEngine short/cover routing tests."""

import config
from orchestration.decision_engine import DecisionEngine
from orchestration.schemas import TradeCandidate
from risk.entry_gates import compute_live_regime
from risk.cooldown import CooldownManager
from risk.risk_governor import RiskGovernor
from risk.trade_budget import TradeBudget


def _portfolio_short_sber(cash=2_000_000):
    return {
        "cash_rub": cash,
        "equity_rub": cash - 50_000,
        "positions_value_rub": -50_000,
        "positions": {
            "SBER": {"quantity": 100, "avg_price": 250.0, "direction": "S"},
        },
        "prices": {"SBER": 260.0},
    }


def test_legacy_cover_approved_flips_to_buy():
    gov = RiskGovernor(TradeBudget(0))
    engine = DecisionEngine.__new__(DecisionEngine)
    engine.risk = gov
    engine.cooldown = CooldownManager(None)
    engine.trace = None

    candidate = TradeCandidate(
        decision_id="c1",
        action="SELL",
        ticker="SBER",
        quantity=50,
        cash_rub=0,
        confidence=0.8,
        priority_score=0.9,
        reasoning="cover",
        tech_payload={"intent_action": "COVER", "recommended_action": "COVER_SHORT"},
    )
    approved, rejected = engine.apply_hard_filters(
        [candidate], _portfolio_short_sber()
    )
    assert len(approved) == 1
    assert approved[0].action == "BUY"
    assert approved[0].quantity == 50


def test_regime_off_allows_short_candidates(monkeypatch):
    monkeypatch.setattr(config, "MARKET_REGIME_ENABLED", False)
    monkeypatch.setattr(config, "ENABLE_SHORT_TRADING", True)
    regime = compute_live_regime({})
    assert regime.allow_new_shorts is True
