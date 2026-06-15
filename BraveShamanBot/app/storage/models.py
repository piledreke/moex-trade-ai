"""Pydantic models used across the persistence + retrieval layer."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Blogger(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    channel_name: str
    channel_url: str
    reputation_score: float = 1.0
    created_at: str | None = None
    updated_at: str | None = None


class Ticker(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    company_name: str | None = None


class TickerMention(BaseModel):
    symbol: str
    confidence: float = 1.0
    mention_source: Literal["dictionary", "regex", "llm", "composite"] = "dictionary"


class PostSignalInput(BaseModel):
    """Structured trade idea persisted in ``post_signals``."""

    ticker: str
    action: Literal["LONG", "SHORT", "HOLD", "NONE"]
    entry_low: float | None = None
    entry_high: float | None = None
    target_price: float | None = None
    stop_loss: float | None = None
    timeframe: str | None = None
    confidence: float | None = None
    manipulation_risk: float | None = None
    post_type: str | None = None
    excerpt: str | None = None


class StoredSignal(BaseModel):
    """Trading signal row linked to a post + channel for HTTP / retriever."""

    signal_id: int
    post_id: int
    timestamp: datetime
    channel_name: str
    channel_url: str
    reputation_score: float
    ticker: str
    action: str
    entry_low: float | None = None
    entry_high: float | None = None
    target_price: float | None = None
    stop_loss: float | None = None
    timeframe: str | None = None
    confidence: float | None = None
    manipulation_risk: float | None = None
    post_type: str | None = None
    excerpt: str | None = None
    source_url: str | None = None
    final_llm_summary: str | None = None


class PostInput(BaseModel):
    """All data required to persist a post + its ticker links."""

    blogger_id: int
    message_id: int
    timestamp: datetime

    raw_text: str | None = None
    transcribed_audio_text: str | None = None
    vision_analysis_text: str | None = None

    final_llm_summary: str

    is_financial: bool = True
    sentiment_score: float | None = None
    importance_score: float | None = None

    source_url: str | None = None

    has_audio: bool = False
    has_video: bool = False
    has_photo: bool = False

    processing_status: Literal["processed", "partial", "failed"] = "processed"
    processing_error: str | None = None

    tickers: list[TickerMention] = Field(default_factory=list)

    #: Trade ideas extracted by composite (or fallback) LLM flows.
    signals: list[PostSignalInput] = Field(default_factory=list)


class StoredPost(BaseModel):
    """Joined row used by the retriever / API."""

    model_config = ConfigDict(from_attributes=True)

    post_id: int
    blogger_id: int
    channel_name: str
    channel_url: str
    reputation_score: float
    message_id: int
    timestamp: datetime
    final_llm_summary: str
    raw_text: str | None = None
    transcribed_audio_text: str | None = None
    vision_analysis_text: str | None = None
    sentiment_score: float | None = None
    importance_score: float | None = None
    source_url: str | None = None
    is_financial: bool = True
    has_audio: bool = False
    has_video: bool = False
    has_photo: bool = False
    tickers: list[str] = Field(default_factory=list)


class NewsItem(BaseModel):
    """The trading agent's view of a single news entry, scoped to one ticker."""

    post_id: int
    ticker: str
    timestamp: datetime
    channel_name: str
    channel_url: str
    reputation_score: float
    final_llm_summary: str
    sentiment_score: float | None = None
    importance_score: float | None = None
    source_url: str | None = None


class MarketSentiment(BaseModel):
    hours: int
    posts_count: int
    avg_sentiment_score: float | None
    weighted_sentiment_score: float | None
    top_positive_tickers: list[str] = Field(default_factory=list)
    top_negative_tickers: list[str] = Field(default_factory=list)
    most_discussed_tickers: list[str] = Field(default_factory=list)
    summary: str
