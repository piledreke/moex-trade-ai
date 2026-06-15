"""HTTP response schemas (thin wrappers over storage models)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.storage.models import MarketSentiment, NewsItem, StoredPost, StoredSignal


class HealthResponse(BaseModel):
    status: str
    db_ok: bool
    fts_enabled: bool
    telegram_enabled: bool
    polza_mock: bool
    posts_count: int
    signals_count: int = 0
    post_signals_table_ok: bool = True
    use_composite_llm: bool = True
    composite_fallback_legacy: bool = True
    last_post_timestamp: datetime | None


class RecentNewsResponse(BaseModel):
    ticker: str
    hours: int
    items: list[NewsItem] = Field(default_factory=list)


class SentimentResponse(MarketSentiment):
    pass


class SearchResponse(BaseModel):
    query: str
    hours: int
    items: list[StoredPost] = Field(default_factory=list)


class RecentSignalsResponse(BaseModel):
    hours: int
    ticker: str | None = None
    limit: int
    items: list[StoredSignal] = Field(default_factory=list)


class TickerInfo(BaseModel):
    id: int
    symbol: str
    company_name: str | None = None


class TickersResponse(BaseModel):
    items: list[TickerInfo]


class BloggerInfo(BaseModel):
    id: int
    channel_name: str
    channel_url: str
    reputation_score: float


class BloggersResponse(BaseModel):
    items: list[BloggerInfo]
