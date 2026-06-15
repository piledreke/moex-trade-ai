"""Round-trip JSON for agent-driven contracts."""

import json

from agents.contracts import (
    AgentThesis,
    MarketRegime,
    NextWakePolicy,
    PositionGuardianPlan,
    WakeCondition,
)
from agents.schemas import TickerAgentDecision


def test_next_wake_policy_roundtrip():
    policy = NextWakePolicy(
        mode="CONDITIONS_OR_TIME",
        min_sleep_minutes=5,
        max_sleep_minutes=45,
        urgency_hint="HIGH",
        wake_conditions=[
            WakeCondition(condition_type="PRICE_BAND", price_from=100.0, price_to=105.0)
        ],
    )
    raw = json.loads(policy.model_dump_json())
    restored = NextWakePolicy.model_validate(raw)
    assert restored.urgency_hint == "HIGH"
    assert len(restored.wake_conditions) == 1


def test_ticker_decision_optional_fields():
    d = TickerAgentDecision.model_validate(
        {
            "secid": "SBER",
            "action": "WATCH",
            "thesis": "wait",
            "next_wake_policy": {
                "mode": "TIME_ONLY",
                "min_sleep_minutes": 10,
                "max_sleep_minutes": 30,
                "urgency_hint": "LOW",
                "wake_conditions": [],
            },
            "agent_thesis": {
                "secid": "SBER",
                "side": "LONG_BIAS",
                "narrative": "test",
                "confidence": 0.6,
                "valid_until_minutes": 90,
            },
        }
    )
    assert d.next_wake_policy is not None
    assert d.agent_thesis.side == "LONG_BIAS"


def test_market_regime_and_guardian_plan():
    regime = MarketRegime(regime="BEAR", confidence=0.7, narrative="risk off")
    plan = PositionGuardianPlan(secid="SBER", side="SHORT", suggested_action="COVER")
    assert regime.regime == "BEAR"
    assert plan.side == "SHORT"
