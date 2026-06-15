"""BraveShaman news / Telegram LLM schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CompositeSignalV2(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ticker: str = ""
    action: str = "NONE"
    entry_low: float | None = None
    entry_high: float | None = None
    target: float | None = None
    stop_loss: float | None = None
    timeframe: str | None = None
    confidence: float | None = None
    excerpt: str | None = None

    @field_validator("ticker")
    @classmethod
    def _upper(cls, v: str) -> str:
        return (v or "").strip().upper()


class PerTickerSentimentItem(BaseModel):
    ticker: str = ""
    sentiment_score: float | None = None
    confidence: float | None = None
    reasoning: str = ""

    @field_validator("ticker")
    @classmethod
    def _upper(cls, v: str) -> str:
        return (v or "").strip().upper()


class CompositePostAnalysisV2(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_financial: bool = False
    tickers: list[str] = Field(default_factory=list)
    sentiment_score: float | None = None
    importance_score: float | None = None
    summary: str = ""
    key_points: list[str] = Field(default_factory=list)
    manipulation_risk: float | None = None
    event_type: str | None = None
    post_type: str | None = None
    signals: list[CompositeSignalV2] = Field(default_factory=list)
    per_ticker_sentiment: list[PerTickerSentimentItem] = Field(default_factory=list)

    @field_validator("tickers", mode="before")
    @classmethod
    def _upper_list(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(t).strip().upper() for t in value if str(t).strip()]


class FinancialFilterOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_financial: bool = False
    post_type: str = "other"
    confidence: float = 0.0
    reasoning: str = ""


class TickerExtractOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tickers: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("tickers", mode="before")
    @classmethod
    def _normalize(cls, value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return []
        out = []
        for item in value:
            if isinstance(item, str):
                out.append({"ticker": item.strip().upper(), "confidence": 0.5})
            elif isinstance(item, dict):
                out.append(
                    {
                        "ticker": str(item.get("ticker", "")).strip().upper(),
                        "confidence": float(item.get("confidence", 0.5)),
                    }
                )
        return out


class PostSummaryOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summary: str = ""
    key_points: list[str] = Field(default_factory=list)
    manipulation_risk: float | None = None
    event_type: str | None = None


class PerTickerSentimentOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[PerTickerSentimentItem] = Field(default_factory=list)


class MarketSentimentOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    market_sentiment: str = "NEUTRAL"
    confidence: float = 0.0
    reasoning: str = ""


class VisionAnalysisOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    description: str = ""
    tickers: list[str] = Field(default_factory=list)
    chart_detected: bool = False
    levels: list[dict[str, Any]] = Field(default_factory=list)
