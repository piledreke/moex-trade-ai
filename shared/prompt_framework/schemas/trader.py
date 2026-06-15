"""Main agent LLM ranker schemas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LLMDecision(BaseModel):
    model_config = ConfigDict(extra="ignore")

    decision_id: str = ""
    action: str = "HOLD"
    ticker: str = ""
    quantity: int = 0
    cash_rub: float = 0.0
    confidence: float = 0.0
    reasoning: str = ""

    @field_validator("action")
    @classmethod
    def _upper_action(cls, v: str) -> str:
        return (v or "HOLD").strip().upper()

    @field_validator("ticker")
    @classmethod
    def _upper_ticker(cls, v: str) -> str:
        return (v or "").strip().upper()


class LLMRankOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    decisions: list[LLMDecision] = Field(default_factory=list)
    portfolio_comment: str = ""
    skipped_candidates: list[str] = Field(default_factory=list)
