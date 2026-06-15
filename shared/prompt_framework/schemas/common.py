"""Schema name -> Pydantic model registry."""

from __future__ import annotations

from typing import Type

from pydantic import BaseModel

from prompt_framework.schemas.trader import LLMRankOutput
from prompt_framework.schemas.tech import LLMAdvisorAdjustment
from prompt_framework.schemas.news import (
    CompositePostAnalysisV2,
    FinancialFilterOutput,
    MarketSentimentOutput,
    PerTickerSentimentOutput,
    PostSummaryOutput,
    TickerExtractOutput,
    VisionAnalysisOutput,
)

SCHEMA_REGISTRY: dict[str, Type[BaseModel]] = {
    "LLMRankOutput": LLMRankOutput,
    "LLMAdvisorAdjustment": LLMAdvisorAdjustment,
    "CompositePostAnalysisV2": CompositePostAnalysisV2,
    "FinancialFilterOutput": FinancialFilterOutput,
    "TickerExtractOutput": TickerExtractOutput,
    "PostSummaryOutput": PostSummaryOutput,
    "PerTickerSentimentOutput": PerTickerSentimentOutput,
    "MarketSentimentOutput": MarketSentimentOutput,
    "VisionAnalysisOutput": VisionAnalysisOutput,
}


def get_schema(name: str) -> Type[BaseModel]:
    if name not in SCHEMA_REGISTRY:
        raise KeyError(f"Unknown output_schema_name: {name}")
    return SCHEMA_REGISTRY[name]
