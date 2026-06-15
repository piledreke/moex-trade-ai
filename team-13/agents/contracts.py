"""Shared Pydantic contracts for agent scheduling, theses, and regime."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

UrgencyHint = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
WakeMode = Literal["TIME_ONLY", "CONDITIONS_OR_TIME", "CONDITIONS_ONLY"]
RegimeLabel = Literal["BULL", "BEAR", "NEUTRAL", "RISK_OFF", "CHOPPY"]
ThesisSide = Literal["LONG_BIAS", "SHORT_BIAS", "NEUTRAL"]
PositionSide = Literal["LONG", "SHORT"]
GuardianAction = Literal["HOLD", "TRIM", "EXIT", "COVER", "ADD_STOP", "WATCH"]


class WakeCondition(BaseModel):
    condition_type: str
    price_from: float | None = None
    price_to: float | None = None
    trigger_above: float | None = None
    trigger_below: float | None = None
    volume_zscore_min: float | None = None
    pnl_pct_min: float | None = None
    pnl_pct_max: float | None = None
    notes: str = ""


class NextWakePolicy(BaseModel):
    mode: WakeMode = "TIME_ONLY"
    min_sleep_minutes: int = 5
    max_sleep_minutes: int = 45
    urgency_hint: UrgencyHint = "MEDIUM"
    wake_conditions: list[WakeCondition] = Field(default_factory=list)


class InvalidationCondition(BaseModel):
    condition_type: str
    description: str = ""
    trigger_value: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ConfirmationCondition(BaseModel):
    condition_type: str
    description: str = ""
    trigger_value: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentThesis(BaseModel):
    secid: str
    side: ThesisSide
    narrative: str
    confidence: float = 0.5
    valid_until_minutes: int = 90
    invalidation_conditions: list[InvalidationCondition] = Field(default_factory=list)
    confirmation_conditions: list[ConfirmationCondition] = Field(default_factory=list)


class AgentMemoryCompact(BaseModel):
    secid: str
    summary: str = ""
    last_actions: list[str] = Field(default_factory=list)
    open_thesis: str | None = None
    updated_at: str | None = None


class RegimeImplications(BaseModel):
    favor_longs: bool = True
    favor_shorts: bool = False
    size_multiplier: float = 1.0
    avoid_new_longs: bool = False
    avoid_new_shorts: bool = False


class MarketRegime(BaseModel):
    regime: RegimeLabel
    confidence: float = 0.5
    narrative: str = ""
    implications: RegimeImplications = Field(default_factory=RegimeImplications)
    valid_until_minutes: int = 60
    next_wake_policy: NextWakePolicy | None = None


class TrailingProtection(BaseModel):
    enabled: bool = False
    trail_pct: float | None = None
    activation_pnl_pct: float | None = None


class PositionGuardianPlan(BaseModel):
    secid: str
    side: PositionSide
    suggested_action: GuardianAction = "HOLD"
    quantity: int | None = None
    urgency: UrgencyHint = "MEDIUM"
    narrative: str = ""
    trailing: TrailingProtection | None = None
    next_wake_policy: NextWakePolicy | None = None
