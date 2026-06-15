"""Validate and normalize AlertPlan output from LLM."""

from __future__ import annotations

import config
from alerting.constants import ALERT_TYPES, PRICE_ZONE_ALERT_TYPES
from alerting.corridor import compute_corridor, ensure_min_corridor_width
from alerting.intent_brief import default_intent_for_alert
from alerting.schemas import AlertIntentBrief, AlertPlan, PlannedAlert
from agents.schemas import TickerDossier


def _needs_price_range(alert_type: str) -> bool:
    return alert_type in PRICE_ZONE_ALERT_TYPES or alert_type in (
        "VWAP_RECLAIM",
        "BREAKDOWN_BELOW_VWAP",
    )


def _needs_trigger(alert_type: str) -> bool:
    return alert_type in ("BUY_BREAKOUT_ZONE", "FLOW_REVERSAL")


def _normalize_intent(
    alert: PlannedAlert,
    dossier: TickerDossier,
    risk_envelope: dict | None = None,
) -> AlertIntentBrief:
    has_position = int(dossier.current_position.get("quantity", 0) or 0) > 0
    side = dossier.current_position.get("side", "")
    has_short = side == "short" or dossier.current_position.get("direction") == "S"
    brief = alert.intent or default_intent_for_alert(
        alert, secid=dossier.secid, has_position=has_position
    )
    if not brief.thesis and alert.reason:
        brief = brief.model_copy(update={"thesis": alert.reason})
    intended = brief.intended_action
    if intended in ("TRIM", "EXIT") and not has_position:
        intended = "WATCH"
        brief = brief.model_copy(update={"intended_action": intended})
    if intended in ("COVER", "TRIM") and not has_short:
        intended = "WATCH"
        brief = brief.model_copy(update={"intended_action": intended})
    if intended == "SHORT" and not (risk_envelope or {}).get("allow_shorts", False):
        intended = "WATCH"
        brief = brief.model_copy(update={"intended_action": intended})
    max_cash = float((risk_envelope or {}).get("max_single_order_cash_rub") or 0)
    min_cash = float((risk_envelope or {}).get("min_order_cash_rub") or 0)
    cash = brief.suggested_cash_rub
    if cash is not None and max_cash > 0:
        cash = min(cash, max_cash)
        if min_cash > 0 and intended in ("BUY", "ADD") and cash < min_cash:
            cash = None
        brief = brief.model_copy(update={"suggested_cash_rub": cash})
    pct = brief.suggested_quantity_pct
    if pct is not None:
        brief = brief.model_copy(update={"suggested_quantity_pct": min(100.0, max(0.0, pct))})
    return brief


def validate_alert_plan(
    plan: AlertPlan,
    dossier: TickerDossier,
    risk_envelope: dict | None = None,
) -> AlertPlan:
    """Clamp corridors, drop invalid alerts, enforce max count."""
    price = dossier.current_price or 0.0
    features = dossier.raw_metrics_compact
    spread = features.spread_bbo
    atr = None
    for tv in dossier.timeframe_views:
        atr = tv.key_levels.get("atr") or atr

    validated: list[PlannedAlert] = []
    for alert in plan.alerts[: config.MAX_ACTIVE_ALERTS_PER_TICKER]:
        if alert.alert_type not in ALERT_TYPES:
            continue
        if alert.ttl_minutes <= 0:
            alert.ttl_minutes = config.ALERT_DEFAULT_TTL_MINUTES

        a = alert.model_copy(deep=True)
        if a.price_from is not None and a.price_to is not None and price > 0:
            a.price_from, a.price_to = ensure_min_corridor_width(
                a.price_from, a.price_to, price, spread_bps=spread, atr=atr
            )
        elif _needs_price_range(a.alert_type) and price > 0 and a.trigger_above is None:
            a.price_from, a.price_to = ensure_min_corridor_width(
                None, None, price, spread_bps=spread, atr=atr
            )
        if _needs_trigger(a.alert_type) and a.trigger_above is None and a.trigger_below is None:
            if price > 0:
                a.trigger_above = round(price * 1.005, 2)
            else:
                continue
        if _needs_price_range(a.alert_type) and a.price_from is None and a.trigger_above is None:
            continue
        a.intent = _normalize_intent(a, dossier, risk_envelope)
        if a.alert_type == "COVER_PRESSURE":
            side = dossier.current_position.get("side", "")
            has_short = side == "short" or dossier.current_position.get("direction") == "S"
            if has_short and str(a.direction).upper() != "S":
                a = a.model_copy(update={"direction": "S"})
        validated.append(a)

    validated = _inject_preferred_price_alerts(validated, dossier, spread_bps=spread, atr=atr)

    return AlertPlan(
        secid=plan.secid.upper(),
        current_action=plan.current_action,
        current_reason=plan.current_reason,
        alerts=validated[: config.MAX_ACTIVE_ALERTS_PER_TICKER],
        recheck_after_minutes=plan.recheck_after_minutes,
    )


def _preferred_entry_from_dossier(dossier: TickerDossier) -> tuple[float | None, str | None]:
    price: float | None = None
    side: str | None = None
    if dossier.sticky_thesis:
        if dossier.sticky_thesis.preferred_entry_price is not None:
            price = float(dossier.sticky_thesis.preferred_entry_price)
        if dossier.sticky_thesis.entry_side:
            side = dossier.sticky_thesis.entry_side
    if dossier.entry_defer_context:
        ctx = dossier.entry_defer_context
        if ctx.preferred_entry_price is not None:
            price = float(ctx.preferred_entry_price)
        if ctx.entry_side:
            side = ctx.entry_side
    return price, side


def _has_price_entry_alert(alerts: list[PlannedAlert]) -> bool:
    price_types = set(PRICE_ZONE_ALERT_TYPES) | {"SHORT_WATCH"}
    return any(a.alert_type in price_types for a in alerts)


def _inject_preferred_price_alerts(
    alerts: list[PlannedAlert],
    dossier: TickerDossier,
    *,
    spread_bps: float | None = None,
    atr: float | None = None,
) -> list[PlannedAlert]:
    if int(dossier.current_position.get("quantity", 0) or 0) > 0:
        return alerts
    pref_price, entry_side = _preferred_entry_from_dossier(dossier)
    if pref_price is None or not entry_side or pref_price <= 0:
        return alerts
    if _has_price_entry_alert(alerts):
        return alerts

    pf, pt = compute_corridor(pref_price, spread_bps=spread_bps, atr=atr)
    if entry_side == "LONG":
        alert_type = "BUY_PULLBACK_ZONE"
        direction = "BUY_WATCH"
        intended = "BUY"
    else:
        alert_type = "SHORT_WATCH"
        direction = "SHORT_WATCH"
        intended = "SHORT"

    rationale = ""
    if dossier.sticky_thesis and dossier.sticky_thesis.entry_price_rationale:
        rationale = dossier.sticky_thesis.entry_price_rationale
    elif dossier.sticky_thesis and dossier.sticky_thesis.thesis:
        rationale = dossier.sticky_thesis.thesis[:200]

    injected = PlannedAlert(
        alert_type=alert_type,
        direction=direction,
        price_from=pf,
        price_to=pt,
        priority="MEDIUM",
        ttl_minutes=config.ALERT_DEFAULT_TTL_MINUTES,
        reason=rationale or f"Preferred {entry_side} entry near {pref_price:.2f}",
        intent=AlertIntentBrief(
            thesis=rationale or f"Wake when price reaches {pref_price:.2f} for {entry_side}",
            intended_action=intended,  # type: ignore[arg-type]
            entry_side=entry_side,  # type: ignore[arg-type]
            preferred_entry_price=pref_price,
            entry_price_rationale=rationale,
            key_levels={
                "preferred_entry": pref_price,
                "zone_low": pf,
                "zone_high": pt,
            },
            source="alert_planner",
        ),
    )
    return [injected] + alerts


def fallback_alert_plan(secid: str, reason: str = "") -> AlertPlan:
    alert = PlannedAlert(
        alert_type="TIME_RECHECK",
        direction="RECHECK",
        priority="LOW",
        ttl_minutes=config.ALERT_DEFAULT_TTL_MINUTES,
        reason=reason or "Scheduled recheck",
    )
    alert.intent = default_intent_for_alert(alert, secid=secid.upper())
    return AlertPlan(
        secid=secid.upper(),
        current_action="WATCH",
        current_reason=reason or "Fallback — planner unavailable",
        alerts=[alert],
        recheck_after_minutes=config.ALERT_REPLAN_INTERVAL_MINUTES,
    )


def plan_to_immediate_wake(plan: AlertPlan) -> tuple[str, str, str, dict] | None:
    """Map BUY_NOW/SELL_NOW to wake event."""
    from alerting.intent_brief import intent_to_payload

    if plan.current_action == "BUY_NOW":
        brief = AlertIntentBrief(
            thesis=plan.current_reason,
            intended_action="BUY",
            source="alert_planner",
        )
        return (
            "IMMEDIATE_BUY_RECHECK",
            plan.secid,
            "HIGH",
            {
                "reason": plan.current_reason,
                "source": "alert_planner",
                "alert_intent": intent_to_payload(brief),
            },
        )
    if plan.current_action == "SELL_NOW":
        brief = AlertIntentBrief(
            thesis=plan.current_reason,
            intended_action="EXIT",
            suggested_quantity_pct=100.0,
            source="alert_planner",
        )
        return (
            "IMMEDIATE_SELL_RECHECK",
            plan.secid,
            "HIGH",
            {
                "reason": plan.current_reason,
                "source": "alert_planner",
                "alert_intent": intent_to_payload(brief),
            },
        )
    return None
