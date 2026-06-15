"""Validator injects price alerts from preferred entry."""

from __future__ import annotations

from alerting.schemas import AlertIntentBrief, AlertPlan, PlannedAlert
from alerting.validators import validate_alert_plan
from agents.schemas import EntryDeferContext, TickerDossier, DataQualityFlags, RawMetricsCompact


def _dossier(**kwargs) -> TickerDossier:
    from datetime import datetime, timezone, timedelta

    MSK = timezone(timedelta(hours=3))
    defaults = dict(
        secid="ROSN",
        timestamp=datetime.now(MSK),
        session_phase="OPEN",
        market_status="ok",
        current_price=400.0,
        data_quality=DataQualityFlags(overall_ok=True),
        raw_metrics_compact=RawMetricsCompact(),
        sticky_thesis=AlertIntentBrief(
            thesis="long on dip",
            intended_action="BUY",
            entry_side="LONG",
            preferred_entry_price=396.0,
            entry_price_rationale="support zone",
        ),
        entry_defer_context=EntryDeferContext(
            defer_count=2,
            max_defers=8,
            remaining=6,
            preferred_entry_price=396.0,
            entry_side="LONG",
        ),
    )
    defaults.update(kwargs)
    return TickerDossier(**defaults)


def test_inject_buy_pullback_when_only_time_recheck():
    plan = AlertPlan(
        secid="ROSN",
        current_action="WATCH",
        alerts=[
            PlannedAlert(
                alert_type="TIME_RECHECK",
                direction="RECHECK",
                ttl_minutes=60,
                reason="fallback",
            )
        ],
    )
    out = validate_alert_plan(plan, _dossier())
    types = [a.alert_type for a in out.alerts]
    assert "BUY_PULLBACK_ZONE" in types or "BUY_BREAKOUT_ZONE" in types
    price_alert = next(a for a in out.alerts if a.alert_type != "TIME_RECHECK")
    assert price_alert.price_from is not None
    assert price_alert.price_to is not None
    assert price_alert.intent is not None
    assert price_alert.intent.preferred_entry_price == 396.0


def test_no_inject_when_position_open():
    plan = AlertPlan(
        secid="ROSN",
        current_action="WATCH",
        alerts=[
            PlannedAlert(
                alert_type="TIME_RECHECK",
                direction="RECHECK",
                ttl_minutes=60,
            )
        ],
    )
    d = _dossier(current_position={"quantity": 10, "side": "long"})
    out = validate_alert_plan(plan, d)
    assert all(a.alert_type == "TIME_RECHECK" for a in out.alerts)
