from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.retriever.data_retriever import DataRetriever
from app.storage.models import PostInput, PostSignalInput, TickerMention


@pytest.mark.asyncio
async def test_get_recent_news(repository) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test", reputation_score=1.2)
    ts = datetime.now(timezone.utc)
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=1,
            timestamp=ts,
            final_llm_summary="Сбер лонг",
            sentiment_score=0.6,
            importance_score=0.8,
            tickers=[TickerMention(symbol="SBER", mention_source="dictionary")],
        )
    )

    retriever = DataRetriever(repository)
    items = await retriever.get_recent_news("SBER", hours=3)
    assert len(items) == 1
    assert items[0].sentiment_score == 0.6
    assert items[0].reputation_score == 1.2


@pytest.mark.asyncio
async def test_get_recent_signals(repository) -> None:
    bid = await repository.upsert_blogger("X", "https://t.me/x")
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=3,
            timestamp=datetime.now(timezone.utc),
            final_llm_summary="x",
            tickers=[TickerMention(symbol="GAZP")],
            signals=[PostSignalInput(ticker="GAZP", action="SHORT")],
        )
    )
    retriever = DataRetriever(repository)
    out = await retriever.get_recent_signals(ticker=None, hours=6, limit=20)
    assert len(out) == 1 and out[0].action == "SHORT"


@pytest.mark.asyncio
async def test_get_market_sentiment_empty(repository) -> None:
    retriever = DataRetriever(repository)
    result = await retriever.get_market_sentiment(hours=3)
    assert result.posts_count == 0
    assert result.avg_sentiment_score is None
    assert result.weighted_sentiment_score is None


@pytest.mark.asyncio
async def test_get_market_sentiment_aggregates(repository) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test", reputation_score=1.0)
    ts = datetime.now(timezone.utc)

    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=1,
            timestamp=ts,
            final_llm_summary="Сбер растёт",
            sentiment_score=0.8,
            importance_score=0.9,
            tickers=[TickerMention(symbol="SBER", mention_source="dictionary")],
        )
    )
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=2,
            timestamp=ts,
            final_llm_summary="Газпром падает",
            sentiment_score=-0.7,
            importance_score=0.5,
            tickers=[TickerMention(symbol="GAZP", mention_source="dictionary")],
        )
    )

    retriever = DataRetriever(repository)
    result = await retriever.get_market_sentiment(hours=3)

    assert result.posts_count == 2
    assert "SBER" in result.most_discussed_tickers
    assert "GAZP" in result.most_discussed_tickers
    assert "SBER" in result.top_positive_tickers
    assert "GAZP" in result.top_negative_tickers
    assert result.weighted_sentiment_score is not None
