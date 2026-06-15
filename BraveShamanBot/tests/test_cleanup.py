from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.jobs.cleanup import run_cleanup
from app.storage.models import PostInput, TickerMention


@pytest.mark.asyncio
async def test_old_posts_removed_new_kept(repository) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test")
    now = datetime.now(timezone.utc)
    old_ts = now - timedelta(days=10)
    fresh_ts = now - timedelta(hours=1)

    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=1,
            timestamp=old_ts,
            final_llm_summary="old",
            tickers=[TickerMention(symbol="SBER", mention_source="dictionary")],
        )
    )
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=2,
            timestamp=fresh_ts,
            final_llm_summary="fresh",
            tickers=[TickerMention(symbol="SBER", mention_source="dictionary")],
        )
    )

    result = await run_cleanup(repository, retention_days=3)
    assert result.deleted_posts == 1
    remaining = await repository.posts_count()
    assert remaining == 1

    items = await repository.fetch_recent_by_ticker("SBER", hours=24)
    assert len(items) == 1
    assert items[0].final_llm_summary == "fresh"
