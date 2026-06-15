"""Alert intent brief helpers — plan-at-post time and sticky thesis."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from alerting.schemas import AlertIntentBrief, PlannedAlert
from agents.schemas import TickerAgentDecision

MSK = timezone(timedelta(hours=3))

_INTENDED_FROM_TICKER = {
    "BUY": "BUY",
    "ADD": "ADD",
    "TRIM": "TRIM",
    "EXIT": "EXIT",
    "SHORT": "SHORT",
    "ADD_SHORT": "SHORT",
    "COVER": "COVER",
    "TRIM_SHORT": "TRIM",
    "HOLD": "WATCH",
    "WATCH": "WATCH",
}

_DEFAULT_FROM_ALERT = {
    "BUY_PULLBACK_ZONE": "BUY",
    "BUY_BREAKOUT_ZONE": "BUY",
    "STOP_ZONE": "TRIM",
    "TAKE_PROFIT_ZONE": "TRIM",
    "TRAILING_PROFIT_PROTECTION": "TRIM",
    "BREAKDOWN_BELOW_VWAP": "EXIT",
    "SELL_PRESSURE_ALERT": "TRIM",
    "SHORT_WATCH": "SHORT",
    "COVER_PRESSURE": "COVER",
    "TIME_RECHECK": "RECHECK",
    "MEGA_ALERT_WAKEUP": "RECHECK",
    "SUPER_NEWS_WAKEUP": "RECHECK",
}


def _now_iso() -> str:
    return datetime.now(MSK).isoformat()


def default_intent_for_alert(
    alert: PlannedAlert,
    *,
    secid: str = "",
    has_position: bool = False,
) -> AlertIntentBrief:
    intended = _DEFAULT_FROM_ALERT.get(alert.alert_type, "WATCH")
    if intended in ("TRIM", "EXIT") and not has_position:
        intended = "WATCH"
    if intended in ("COVER", "TRIM") and not has_position:
        intended = "WATCH"
    key_levels: dict[str, float] = {}
    if alert.price_from is not None and alert.price_to is not None:
        key_levels["zone_low"] = min(alert.price_from, alert.price_to)
        key_levels["zone_high"] = max(alert.price_from, alert.price_to)
    if alert.trigger_above is not None:
        key_levels["trigger_above"] = alert.trigger_above
    if alert.trigger_below is not None:
        key_levels["stop_below"] = alert.trigger_below
    return AlertIntentBrief(
        thesis=alert.reason or f"Monitor {alert.alert_type} for {secid}",
        intended_action=intended,
        invalidation=[],
        key_levels=key_levels,
        planned_at=_now_iso(),
        source="alert_planner",
    )


def _entry_side_from_decision(decision: TickerAgentDecision) -> str | None:
    if decision.entry_side:
        return decision.entry_side
    if decision.action in ("BUY", "ADD"):
        return "LONG"
    if decision.action in ("SHORT", "ADD_SHORT"):
        return "SHORT"
    if decision.action in ("WATCH", "HOLD") and decision.preferred_entry_price:
        return decision.entry_side
    return None


def intent_from_ticker_decision(
    decision: TickerAgentDecision,
    *,
    cycle_id: str | None = None,
) -> AlertIntentBrief:
    intended = _INTENDED_FROM_TICKER.get(decision.action, "WATCH")
    suggested_pct: float | None = None
    if decision.action in ("TRIM", "EXIT", "COVER", "TRIM_SHORT"):
        suggested_pct = 50.0 if decision.action in ("TRIM", "TRIM_SHORT") else 100.0
    entry_side = _entry_side_from_decision(decision)
    key_levels: dict[str, float] = {}
    if decision.preferred_entry_price is not None:
        key_levels["preferred_entry"] = float(decision.preferred_entry_price)
    return AlertIntentBrief(
        thesis=decision.thesis or decision.action,
        intended_action=intended,
        suggested_cash_rub=decision.desired_cash_rub,
        suggested_quantity_pct=suggested_pct,
        invalidation=list(decision.invalidation_conditions or []),
        key_levels=key_levels,
        entry_side=entry_side,  # type: ignore[arg-type]
        preferred_entry_price=decision.preferred_entry_price,
        entry_price_rationale=decision.entry_price_rationale or "",
        planned_at=_now_iso(),
        source="ticker_analyst",
        cycle_id=cycle_id,
    )


def parse_intent_brief(data: dict[str, Any] | None) -> AlertIntentBrief | None:
    if not data:
        return None
    try:
        return AlertIntentBrief.model_validate(data)
    except Exception:
        return None


def intent_to_payload(brief: AlertIntentBrief | None) -> dict[str, Any] | None:
    if brief is None:
        return None
    return brief.model_dump(mode="json")


def format_wake_trigger_context(
    *,
    event_type: str | None = None,
    alert_type: str | None = None,
    trigger_reason: str | None = None,
    wake_intent: AlertIntentBrief | None = None,
    sticky: AlertIntentBrief | None = None,
) -> str:
    parts: list[str] = []
    label = alert_type or event_type or "WAKE"
    if trigger_reason:
        parts.append(f"[{label}] {trigger_reason}")
    else:
        parts.append(f"[{label}]")
    if wake_intent:
        size = ""
        if wake_intent.suggested_cash_rub:
            size = f" ~{wake_intent.suggested_cash_rub:.0f} RUB"
        elif wake_intent.suggested_quantity_pct:
            size = f" ~{wake_intent.suggested_quantity_pct:.0f}%"
        parts.append(
            f"plan: {wake_intent.intended_action}{size} — {wake_intent.thesis[:120]}"
        )
        if wake_intent.invalidation:
            parts.append(f"invalidate: {'; '.join(wake_intent.invalidation[:3])}")
    if sticky:
        parts.append(f"sticky: {sticky.intended_action} — {sticky.thesis[:100]}")
        if sticky.invalidation:
            parts.append(f"sticky_invalidate: {'; '.join(sticky.invalidation[:2])}")
    return " | ".join(parts) if parts else "No wake context"
