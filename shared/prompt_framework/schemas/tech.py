"""Moex tech advisor LLM schema."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class LLMAdvisorAdjustment(BaseModel):
    model_config = ConfigDict(extra="ignore")

    score_adjustment: int = Field(default=0, ge=-10, le=10)
    confidence_adjustment: float = Field(default=0.0, ge=-0.15, le=0.15)
    final_comment: str = ""
    risks: list[str] = Field(default_factory=list)
    supporting_reasons: list[str] = Field(default_factory=list)
    should_keep_hard_veto: bool = True
    disagreement: bool = False
