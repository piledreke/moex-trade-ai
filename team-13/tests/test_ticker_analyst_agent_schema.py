"""Tests for TickerAnalystAgent schema validation."""

import config
from agents.schemas import TickerAgentDecision
from agents.validators import validate_ticker_decision


def _validate(
    decision,
    *,
    has_position=False,
    position_qty=0,
    has_long=False,
    has_short=False,
    data_quality_ok=True,
    allow_shorts=False,
):
    return validate_ticker_decision(
        decision,
        has_position=has_position,
        position_qty=position_qty,
        has_long=has_long,
        has_short=has_short,
        data_quality_ok=data_quality_ok,
        max_single_order_cash=120_000,
        max_additional_position_cash=200_000,
        allow_shorts=allow_shorts,
    )


def test_watch_with_preferred_entry_price_fields():
    d = TickerAgentDecision(
        secid="ROSN",
        action="WATCH",
        thesis="Enter long at 396 on pullback",
        entry_side="LONG",
        preferred_entry_price=396.0,
        entry_price_rationale="VWAP support",
    )
    assert d.preferred_entry_price == 396.0
    assert d.entry_side == "LONG"


def test_json_validates():
    d = TickerAgentDecision.model_validate(
        {
            "secid": "SBER",
            "action": "BUY",
            "desired_cash_rub": 100_000,
            "urgency": "MEDIUM",
            "conviction": "HIGH",
            "time_horizon_minutes": 60,
            "thesis": "Strong momentum",
            "reasons_to_act": ["volume"],
            "reasons_to_wait": [],
            "invalidation_conditions": [],
            "data_concerns": [],
        }
    )
    assert d.action == "BUY"


def test_buy_requires_desired_cash_rub():
    from tests.commission_fixtures import COMMISSION_OK

    decision = TickerAgentDecision(
        secid="SBER",
        action="BUY",
        desired_cash_rub=100_000,
        thesis="test",
        **COMMISSION_OK,
    )
    validated, status, _ = _validate(decision)
    assert validated.desired_cash_rub == 100_000
    assert status == "approved"


def test_buy_without_cash_fallback():
    decision = TickerAgentDecision(secid="SBER", action="BUY", thesis="test")
    validated, status, _ = _validate(decision)
    assert validated.action == "WATCH"
    assert status == "fallback"


def test_trim_requires_quantity():
    decision = TickerAgentDecision(
        secid="SBER",
        action="TRIM",
        desired_quantity=50,
        thesis="take profit",
    )
    validated, status, _ = _validate(
        decision, has_position=True, position_qty=100, has_long=True
    )
    assert validated.desired_quantity == 50
    assert status == "approved"


def test_sell_without_position_forbidden():
    decision = TickerAgentDecision(
        secid="SBER",
        action="EXIT",
        desired_quantity=10,
        thesis="exit",
    )
    validated, status, _ = _validate(decision)
    assert validated.action == "HOLD"
    assert status == "fallback"


def test_short_when_disabled_fallback():
    decision = TickerAgentDecision(
        secid="SBER",
        action="SHORT",
        desired_cash_rub=100000,
        thesis="bearish",
    )
    validated, status, _ = _validate(decision, allow_shorts=False)
    assert validated.action == "WATCH"
    assert status == "fallback"


def test_short_when_enabled(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_SHORT_TRADING", True)
    from tests.commission_fixtures import COMMISSION_OK

    decision = TickerAgentDecision(
        secid="SBER",
        action="SHORT",
        desired_cash_rub=100000,
        thesis="bearish",
        **COMMISSION_OK,
    )
    validated, status, _ = _validate(decision, allow_shorts=True)
    assert validated.action == "SHORT"
    assert status in ("approved", "adjusted")
    monkeypatch.setattr(config, "ENABLE_SHORT_TRADING", False)


def test_cover_requires_short():
    decision = TickerAgentDecision(
        secid="SBER",
        action="COVER",
        desired_quantity=10,
        thesis="cover",
    )
    validated, status, _ = _validate(
        decision, has_position=True, position_qty=20, has_short=True
    )
    assert validated.action == "COVER"
    assert status == "approved"


def test_stale_blocks_buy():
    from tests.commission_fixtures import COMMISSION_OK

    decision = TickerAgentDecision(
        secid="SBER",
        action="BUY",
        desired_cash_rub=20000,
        thesis="test",
        **COMMISSION_OK,
    )
    validated, status, _ = _validate(decision, data_quality_ok=False)
    assert validated.action == "WATCH"
    assert status == "fallback"
