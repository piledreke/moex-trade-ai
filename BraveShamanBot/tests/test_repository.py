from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.storage.models import PostInput, PostSignalInput, TickerMention


@pytest.mark.asyncio
async def test_upsert_blogger(repository) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test")
    assert bid > 0
    same = await repository.upsert_blogger("Test", "https://t.me/test")
    assert same == bid

    bloggers = await repository.list_bloggers()
    assert len(bloggers) == 1
    assert bloggers[0].channel_url == "https://t.me/test"


@pytest.mark.asyncio
async def test_insert_post_and_links(repository) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test")
    ts = datetime.now(timezone.utc)
    pid = await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=10,
            timestamp=ts,
            raw_text="Сбер на максимумах",
            final_llm_summary="Сбер растёт",
            sentiment_score=0.5,
            importance_score=0.7,
            tickers=[TickerMention(symbol="SBER", mention_source="dictionary")],
        )
    )
    assert pid is not None and pid > 0

    items = await repository.fetch_recent_by_ticker("SBER", hours=24)
    assert len(items) == 1
    assert items[0].ticker == "SBER"
    assert items[0].sentiment_score == 0.5


@pytest.mark.asyncio
async def test_insert_post_with_signals_and_fetch(repository) -> None:
    bid = await repository.upsert_blogger("Sig", "https://t.me/sig")
    ts = datetime.now(timezone.utc)
    pid = await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=901,
            timestamp=ts,
            final_llm_summary="[test] SBER long idea",
            tickers=[TickerMention(symbol="SBER", mention_source="composite")],
            signals=[
                PostSignalInput(
                    ticker="SBER",
                    action="LONG",
                    entry_low=278.5,
                    target_price=292.0,
                    stop_loss=272.0,
                    timeframe="1-4w",
                    confidence=0.7,
                    manipulation_risk=0.25,
                    post_type="technical",
                    excerpt="breakout daily",
                )
            ],
        )
    )
    assert pid is not None

    rows_all = await repository.fetch_recent_signals(hours=48, limit=10)
    assert len(rows_all) == 1
    assert rows_all[0].ticker == "SBER"
    assert rows_all[0].action == "LONG"

    rows_t = await repository.fetch_recent_signals(ticker="GAZP", hours=48, limit=10)
    assert rows_t == []


@pytest.mark.asyncio
async def test_insert_post_dedupes_duplicate_signals(repository) -> None:
    bid = await repository.upsert_blogger("Dup", "https://t.me/dup")
    ts = datetime.now(timezone.utc)
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=902,
            timestamp=ts,
            final_llm_summary="dup signals",
            tickers=[TickerMention(symbol="SBER")],
            signals=[
                PostSignalInput(ticker="SBER", action="HOLD", confidence=0.2),
                PostSignalInput(ticker="SBER", action="LONG", confidence=0.9),
            ],
        )
    )
    rows = await repository.fetch_recent_signals(ticker="SBER", hours=48, limit=10)
    assert len(rows) == 1
    assert rows[0].action == "LONG"


@pytest.mark.asyncio
async def test_fetch_recent_signals_trade_only(repository) -> None:
    bid = await repository.upsert_blogger("None", "https://t.me/none")
    ts = datetime.now(timezone.utc)
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=903,
            timestamp=ts,
            final_llm_summary="none signal",
            tickers=[TickerMention(symbol="LKOH")],
            signals=[PostSignalInput(ticker="LKOH", action="NONE")],
        )
    )
    all_rows = await repository.fetch_recent_signals(hours=48, limit=10)
    trade_rows = await repository.fetch_recent_signals(hours=48, limit=10, exclude_none=True)
    assert len(all_rows) == 1
    assert all_rows[0].action == "NONE"
    assert trade_rows == []


@pytest.mark.asyncio
async def test_duplicate_post_ignored(repository) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test")
    ts = datetime.now(timezone.utc)
    payload = PostInput(
        blogger_id=bid,
        message_id=42,
        timestamp=ts,
        final_llm_summary="Test summary",
        tickers=[TickerMention(symbol="GAZP", mention_source="dictionary")],
    )
    first = await repository.insert_post(payload)
    second = await repository.insert_post(payload)
    assert first is not None
    assert second is None
    count = await repository.posts_count()
    assert count == 1


@pytest.mark.asyncio
async def test_fetch_recent_by_ticker_respects_window(repository) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test")
    now = datetime.now(timezone.utc)
    old_ts = now - timedelta(hours=48)
    for idx, ts in enumerate([now, old_ts]):
        await repository.insert_post(
            PostInput(
                blogger_id=bid,
                message_id=100 + idx,
                timestamp=ts,
                final_llm_summary=f"summary {idx}",
                tickers=[TickerMention(symbol="GAZP", mention_source="dictionary")],
            )
        )
    items = await repository.fetch_recent_by_ticker("GAZP", hours=3)
    assert len(items) == 1
    assert items[0].final_llm_summary == "summary 0"


@pytest.mark.asyncio
async def test_search_fts_returns_recent(repository) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test")
    now = datetime.now(timezone.utc)
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=200,
            timestamp=now,
            raw_text="Сегодня дивиденды Сбер платит щедро",
            final_llm_summary="Сбер платит дивиденды",
            tickers=[TickerMention(symbol="SBER", mention_source="dictionary")],
        )
    )
    items = await repository.search_fts("дивиденды", hours=24, limit=10)
    assert len(items) == 1
    assert "дивиденды" in (items[0].final_llm_summary + items[0].raw_text).lower()
