"""Public interface for the trading agent.

Either imported as a Python class, or exposed over HTTP via FastAPI."""
from __future__ import annotations

import logging
from collections import Counter, defaultdict

from app.storage.models import MarketSentiment, NewsItem, StoredPost, StoredSignal
from app.storage.repository import NewsRepository

logger = logging.getLogger(__name__)


class DataRetriever:
    def __init__(self, repository: NewsRepository) -> None:
        self.repository = repository

    async def get_recent_news(self, ticker: str, hours: int) -> list[NewsItem]:
        return await self.repository.fetch_recent_by_ticker(ticker, hours=hours)

    async def search_news(self, query: str, hours: int = 24, limit: int = 20) -> list[StoredPost]:
        if not (query or "").strip():
            return []
        return await self.repository.search_fts(query.strip(), hours=hours, limit=limit)

    async def get_recent_signals(
        self,
        *,
        ticker: str | None,
        hours: int,
        limit: int = 100,
        actions: list[str] | None = None,
        min_confidence: float | None = None,
        exclude_none: bool = False,
    ) -> list[StoredSignal]:
        cleaned = ticker.strip().upper() if ticker and ticker.strip() else None
        return await self.repository.fetch_recent_signals(
            ticker=cleaned,
            hours=hours,
            limit=limit,
            actions=actions,
            min_confidence=min_confidence,
            exclude_none=exclude_none,
        )

    async def get_market_sentiment(self, hours: int) -> MarketSentiment:
        posts = await self.repository.fetch_recent_window(hours=hours)

        if not posts:
            return MarketSentiment(
                hours=hours,
                posts_count=0,
                avg_sentiment_score=None,
                weighted_sentiment_score=None,
                top_positive_tickers=[],
                top_negative_tickers=[],
                most_discussed_tickers=[],
                summary="Нет постов за указанный период.",
            )

        sentiments = [p.sentiment_score for p in posts if p.sentiment_score is not None]
        avg_sentiment = round(sum(sentiments) / len(sentiments), 3) if sentiments else None

        weighted_numer = 0.0
        weighted_denom = 0.0
        ticker_sentiment_sum: dict[str, float] = defaultdict(float)
        ticker_sentiment_weight: dict[str, float] = defaultdict(float)
        ticker_count: Counter[str] = Counter()

        for post in posts:
            sentiment = post.sentiment_score or 0.0
            importance = post.importance_score if post.importance_score is not None else 0.5
            reputation = post.reputation_score if post.reputation_score is not None else 1.0
            weight = max(0.0, importance) * max(0.0, reputation)
            if weight > 0:
                weighted_numer += sentiment * weight
                weighted_denom += weight
            for symbol in post.tickers:
                ticker_count[symbol] += 1
                if weight > 0:
                    ticker_sentiment_sum[symbol] += sentiment * weight
                    ticker_sentiment_weight[symbol] += weight

        weighted = (
            round(weighted_numer / weighted_denom, 3) if weighted_denom > 0 else None
        )

        ticker_scores: dict[str, float] = {}
        for symbol, total_weight in ticker_sentiment_weight.items():
            if total_weight <= 0:
                continue
            ticker_scores[symbol] = ticker_sentiment_sum[symbol] / total_weight

        sorted_pos = sorted(ticker_scores.items(), key=lambda kv: kv[1], reverse=True)
        sorted_neg = sorted(ticker_scores.items(), key=lambda kv: kv[1])

        top_positive = [s for s, sc in sorted_pos if sc > 0.05][:5]
        top_negative = [s for s, sc in sorted_neg if sc < -0.05][:5]
        most_discussed = [s for s, _ in ticker_count.most_common(5)]

        if avg_sentiment is None:
            tone = "нет оценок тональности"
        elif avg_sentiment > 0.15:
            tone = "в целом позитивный"
        elif avg_sentiment < -0.15:
            tone = "в целом негативный"
        else:
            tone = "нейтральный"

        summary = (
            f"За {hours} ч. {len(posts)} постов, рыночный фон {tone}. "
            f"Обсуждаемые тикеры: {', '.join(most_discussed) or '—'}."
        )

        return MarketSentiment(
            hours=hours,
            posts_count=len(posts),
            avg_sentiment_score=avg_sentiment,
            weighted_sentiment_score=weighted,
            top_positive_tickers=top_positive,
            top_negative_tickers=top_negative,
            most_discussed_tickers=most_discussed,
            summary=summary,
        )
