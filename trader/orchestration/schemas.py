"""Data structures for orchestrated trading decisions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional
import uuid


ActionType = Literal["BUY", "SELL", "HOLD"]


@dataclass
class RiskDecision:
    allowed: bool
    reason: str
    adjusted_quantity: int = 0
    adjusted_cash_rub: float = 0.0
    payload: dict = field(default_factory=dict)


@dataclass
class TradeCandidate:
    decision_id: str
    action: ActionType
    ticker: str
    quantity: int
    cash_rub: float
    confidence: float
    priority_score: float
    reasoning: str
    news_payload: dict = field(default_factory=dict)
    tech_payload: dict = field(default_factory=dict)
    risk_payload: dict = field(default_factory=dict)
    status: str = "candidate"
    final_reason: str = ""

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex[:16]


@dataclass
class BuyCandidatePreview:
    ticker: str
    composite_score: float
    news_signal: dict = field(default_factory=dict)
    tech_recommendation: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


@dataclass
class ExitCandidate:
    ticker: str
    quantity: int
    priority_score: float
    recommended_action: str
    tech_payload: dict = field(default_factory=dict)
    news_payload: dict = field(default_factory=dict)
    reasoning: str = ""


@dataclass
class TradeDecision:
    """Final decision ready for execution."""

    decision_id: str
    action: ActionType
    ticker: str
    quantity: int
    cash_rub: float
    confidence: float
    reasoning: str
    news_payload: dict = field(default_factory=dict)
    tech_payload: dict = field(default_factory=dict)
    risk_payload: dict = field(default_factory=dict)
    llm_reasoning: str = ""
    final_reason: str = ""
    status: str = "approved"

    def to_dict(self) -> dict:
        return {
            "decision_id": self.decision_id,
            "action": self.action,
            "secid": self.ticker,
            "ticker": self.ticker,
            "quantity": self.quantity,
            "cash_rub": self.cash_rub,
            "confidence": self.confidence,
            "reasoning": self.reasoning,
            "llm_reasoning": self.llm_reasoning,
            "final_reason": self.final_reason,
            "status": self.status,
        }
