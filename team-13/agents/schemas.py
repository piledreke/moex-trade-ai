"""Pydantic schemas for agent-driven trading decisions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from alerting.schemas import AlertIntentBrief
from agents.contracts import AgentMemoryCompact, AgentThesis, MarketRegime, NextWakePolicy


TickerAction = Literal[
    "BUY", "ADD", "HOLD", "TRIM", "EXIT", "WATCH",
    "SHORT", "ADD_SHORT", "COVER", "TRIM_SHORT",
]
EntrySide = Literal["LONG", "SHORT"]
PortfolioAction = Literal[
    "BUY", "ADD", "TRIM", "EXIT", "HOLD",
    "SHORT", "ADD_SHORT", "COVER", "TRIM_SHORT",
]
ExecutionAction = Literal["BUY", "SELL", "HOLD"]
UrgencyLevel = Literal["LOW", "MEDIUM", "HIGH"]
ConvictionLevel = Literal["LOW", "MEDIUM", "HIGH"]
ValidationStatus = Literal["approved", "adjusted", "rejected", "fallback"]


class TimeframeView(BaseModel):
    interval: str
    trend_label: str = "range"
    summary: str = ""
    key_levels: dict[str, float | None] = Field(default_factory=dict)
    last_bars: list[str] = Field(default_factory=list)


class AccumulatedMegaAlert(BaseModel):
    alert_type: str
    bar_ts: str
    detected_at: str
    tier: str = "buffer"
    summary: str | None = None
    replan_epoch: int | None = None


class RawMetricsCompact(BaseModel):
    price_from_open_pct: float | None = None
    price_change_last_15m_pct: float | None = None
    price_change_last_60m_pct: float | None = None
    volume_today: float | None = None
    volume_zscore: float | None = None
    buy_sell_imbalance: float | None = None
    disb: float | None = None
    spread_bbo: float | None = None
    spread_1mio: float | None = None
    orderbook_imbalance: float | None = None
    latest_alerts: list[str] = Field(default_factory=list)
    hhi_metrics: dict[str, float | None] = Field(default_factory=dict)
    vwap_relation: str | None = None
    day_high_distance_pct: float | None = None
    day_low_distance_pct: float | None = None
    technical_score: float | None = None
    recommended_action: str | None = None
    giga_momentum_total_rank: int | None = None
    giga_momentum_percentile: float | None = None
    giga_imbalance_vol_median: float | None = None
    giga_spread_bbo_q80: float | None = None
    giga_stoch_k: float | None = None


class DataQualityFlags(BaseModel):
    algopack_stale: bool = False
    marketdata_stale: bool = False
    news_stale: bool = False
    algopack_age_seconds: float | None = None
    marketdata_age_seconds: float | None = None
    news_age_seconds: float | None = None
    regime_age_seconds: float | None = None
    worker_health: dict[str, str] = Field(default_factory=dict)
    overall_ok: bool = True
    warnings: list[str] = Field(default_factory=list)


class EntryDeferContext(BaseModel):
    defer_count: int = 0
    max_defers: int = 8
    remaining: int = 8
    preferred_entry_price: float | None = None
    entry_side: EntrySide | None = None
    force_entry_required: bool = False


class TickerDossier(BaseModel):
    secid: str
    timestamp: datetime
    session_phase: str
    market_status: str
    current_price: float | None = None
    intraday_price_action: str = ""
    last_candles_summary: str = ""
    timeframe_views: list[TimeframeView] = Field(default_factory=list)
    market_relative: str = ""
    volume_flow_summary: str = ""
    orderbook_summary: str = ""
    alerts_summary: str = ""
    mega_alert_context: str = ""
    accumulated_mega_alerts: list[AccumulatedMegaAlert] = Field(default_factory=list)
    wake_trigger_context: str = ""
    wake_alert_intent: AlertIntentBrief | None = None
    sticky_thesis: AlertIntentBrief | None = None
    entry_defer_context: EntryDeferContext | None = None
    hi2_summary: str = ""
    news_summary: str = ""
    current_position: dict[str, Any] = Field(default_factory=dict)
    recent_bot_activity: list[dict[str, Any]] = Field(default_factory=list)
    risks_observed: list[str] = Field(default_factory=list)
    data_quality: DataQualityFlags = Field(default_factory=DataQualityFlags)
    raw_metrics_compact: RawMetricsCompact = Field(default_factory=RawMetricsCompact)
    active_thesis: AgentThesis | None = None
    market_regime: MarketRegime | None = None
    agent_memory: AgentMemoryCompact | None = None
    consolidated_memory: dict[str, Any] = Field(default_factory=dict)


class MarketSessionDossier(BaseModel):
    timestamp: datetime
    session_phase: str
    portfolio_state: dict[str, Any]
    market_overview: str
    market_context: dict[str, Any] = Field(default_factory=dict)
    tickers: list[TickerDossier]
    open_positions: list[dict[str, Any]]
    risk_envelope: dict[str, Any]
    daily_trade_context: dict[str, Any]


class TickerAgentDecision(BaseModel):
    secid: str
    action: TickerAction
    desired_cash_rub: float | None = None
    desired_quantity: int | None = None
    urgency: UrgencyLevel = "LOW"
    conviction: ConvictionLevel = "MEDIUM"
    time_horizon_minutes: int = 60
    thesis: str = ""
    expected_target_move_pct: float | None = None
    expected_stop_loss_pct: float | None = None
    expected_net_pnl_pct: float | None = None
    win_probability: float | None = None
    reasons_to_act: list[str] = Field(default_factory=list)
    reasons_to_wait: list[str] = Field(default_factory=list)
    invalidation_conditions: list[str] = Field(default_factory=list)
    data_concerns: list[str] = Field(default_factory=list)
    entry_side: EntrySide | None = None
    preferred_entry_price: float | None = None
    entry_price_rationale: str = ""
    next_wake_policy: NextWakePolicy | None = None
    agent_thesis: AgentThesis | None = None


class TradeIntent(BaseModel):
    intent_id: str
    secid: str
    action: PortfolioAction
    cash_rub: float | None = None
    quantity: int | None = None
    priority: UrgencyLevel = "MEDIUM"
    reasoning: str = ""
    source_agent_thesis: str = ""
    expected_target_move_pct: float | None = None
    expected_stop_loss_pct: float | None = None
    expected_net_pnl_pct: float | None = None
    win_probability: float | None = None


class PortfolioAgentDecision(BaseModel):
    decisions: list[TradeIntent] = Field(default_factory=list)
    skipped_opportunities: list[dict[str, Any]] = Field(default_factory=list)
    portfolio_comment: str = ""
    next_wake_policy: NextWakePolicy | None = None


class ValidatedTradeDecision(BaseModel):
    intent_id: str
    secid: str
    action: ExecutionAction
    intent_action: PortfolioAction | None = None
    cash_rub: float | None = None
    quantity: int | None = None
    priority: UrgencyLevel = "MEDIUM"
    status: ValidationStatus = "approved"
    original_cash_rub: float | None = None
    original_quantity: int | None = None
    adjustment_reason: str | None = None
    rejection_reason: str | None = None
    reasoning: str = ""
    source_agent_thesis: str = ""


class TickerAgentDecisionInput(BaseModel):
    dossier: TickerDossier
    risk_envelope: dict[str, Any]


class PortfolioAgentDecisionInput(BaseModel):
    session: MarketSessionDossier
    ticker_decisions: list[TickerAgentDecision]


def ticker_action_schema_json() -> str:
    return TickerAgentDecision.model_json_schema()


def portfolio_action_schema_json() -> str:
    return PortfolioAgentDecision.model_json_schema()
