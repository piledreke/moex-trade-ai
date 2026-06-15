"""Pydantic schemas for alert planning and wake events."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


AlertPriority = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
CurrentAction = Literal["BUY_NOW", "SELL_NOW", "HOLD", "WATCH"]
IntentAction = Literal["BUY", "ADD", "TRIM", "EXIT", "WATCH", "RECHECK", "SHORT", "COVER"]
IntentSource = Literal["alert_planner", "ticker_analyst"]
EntrySide = Literal["LONG", "SHORT"]


class AlertIntentBrief(BaseModel):
    thesis: str = ""
    intended_action: IntentAction = "WATCH"
    suggested_cash_rub: float | None = None
    suggested_quantity_pct: float | None = None
    invalidation: list[str] = Field(default_factory=list)
    key_levels: dict[str, float] = Field(default_factory=dict)
    entry_side: EntrySide | None = None
    preferred_entry_price: float | None = None
    entry_price_rationale: str = ""
    planned_at: str = ""
    source: IntentSource = "alert_planner"
    cycle_id: str | None = None


class PlannedAlert(BaseModel):
    alert_type: str
    direction: str
    price_from: float | None = None
    price_to: float | None = None
    trigger_above: float | None = None
    trigger_below: float | None = None
    priority: AlertPriority = "MEDIUM"
    ttl_minutes: int = 90
    reason: str = ""
    required_confirmations: list[str] = Field(default_factory=list)
    intent: AlertIntentBrief | None = None

    @model_validator(mode="after")
    def _ttl_positive(self) -> "PlannedAlert":
        if self.ttl_minutes <= 0:
            raise ValueError("ttl_minutes must be positive")
        return self


class AlertPlan(BaseModel):
    secid: str
    current_action: CurrentAction = "WATCH"
    current_reason: str = ""
    alerts: list[PlannedAlert] = Field(default_factory=list)
    recheck_after_minutes: int | None = None

    @model_validator(mode="after")
    def _validate_alerts(self) -> "AlertPlan":
        if self.current_action in ("BUY_NOW", "SELL_NOW") and self.alerts:
            pass
        return self


class ActiveAlertRecord(BaseModel):
    id: int | None = None
    alert_id: str
    secid: str
    alert_type: str
    direction: str
    price_from: float | None = None
    price_to: float | None = None
    trigger_above: float | None = None
    trigger_below: float | None = None
    condition_json: dict[str, Any] = Field(default_factory=dict)
    intent_json: AlertIntentBrief | None = None
    priority: str = "MEDIUM"
    reason: str = ""
    created_at: str = ""
    updated_at: str = ""
    expires_at: str = ""
    status: str = "active"
    last_triggered_at: str | None = None


class WakeEventRecord(BaseModel):
    id: int | None = None
    ts: str
    event_type: str
    secid: str | None = None
    priority: str = "MEDIUM"
    payload_json: dict[str, Any] = Field(default_factory=dict)
    status: str = "pending"
    processed_at: str | None = None


class MegaAlertBufferRecord(BaseModel):
    id: int | None = None
    secid: str
    alert_type: str
    bar_ts: str
    detected_at: str
    replan_epoch: int = 0
    tier: str = "buffer"
    status: str = "pending"
    wake_event_id: int | None = None
    payload_json: dict[str, Any] = Field(default_factory=dict)


def alert_plan_schema_json() -> dict[str, Any]:
    return AlertPlan.model_json_schema()
