from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.server import create_app
from app.storage.models import PostInput, PostSignalInput, TickerMention


@pytest.fixture
def api_client(repository):
    app = create_app(repository=repository, database=repository._db, own_db=False)
    with TestClient(app) as client:
        yield client


def test_health(api_client) -> None:
    resp = api_client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["db_ok"] is True
    assert body["polza_mock"] is True
    assert body["post_signals_table_ok"] is True
    assert "use_composite_llm" in body
    assert "signals_count" in body


@pytest.mark.asyncio
async def test_recent_news_endpoint(repository, api_client) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test")
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=1,
            timestamp=datetime.now(timezone.utc),
            final_llm_summary="Sber summary",
            sentiment_score=0.4,
            importance_score=0.5,
            tickers=[TickerMention(symbol="SBER", mention_source="dictionary")],
        )
    )

    resp = api_client.get("/news/recent", params={"ticker": "SBER", "hours": 3})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ticker"] == "SBER"
    assert len(body["items"]) == 1
    assert body["items"][0]["final_llm_summary"] == "Sber summary"


def test_recent_news_rejects_unknown_ticker(api_client) -> None:
    resp = api_client.get("/news/recent", params={"ticker": "AAPL", "hours": 3})
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_recent_signals_endpoint(repository, api_client) -> None:
    bid = await repository.upsert_blogger("Sig", "https://t.me/sig")
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=7,
            timestamp=datetime.now(timezone.utc),
            final_llm_summary="signal summary",
            tickers=[TickerMention(symbol="SBER")],
            signals=[
                PostSignalInput(ticker="SBER", action="HOLD"),
            ],
        )
    )

    resp = api_client.get("/signals/recent", params={"hours": 24})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["ticker"] == "SBER"
    assert body["items"][0]["action"] == "HOLD"

    r2 = api_client.get("/signals/recent", params={"hours": 24, "ticker": "SBER"})
    assert r2.status_code == 200
    assert len(r2.json()["items"]) == 1


def test_recent_signals_rejects_unknown_ticker(api_client) -> None:
    resp = api_client.get("/signals/recent", params={"ticker": "AAPL"})
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_recent_signals_trade_only(repository, api_client) -> None:
    bid = await repository.upsert_blogger("T", "https://t.me/t")
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=8,
            timestamp=datetime.now(timezone.utc),
            final_llm_summary="s",
            tickers=[TickerMention(symbol="LKOH")],
            signals=[PostSignalInput(ticker="LKOH", action="NONE")],
        )
    )
    all_resp = api_client.get("/signals/recent", params={"hours": 24})
    trade_resp = api_client.get("/signals/recent", params={"hours": 24, "trade_only": True})
    assert len(all_resp.json()["items"]) == 1
    assert trade_resp.json()["items"] == []


@pytest.mark.asyncio
async def test_sentiment_endpoint(repository, api_client) -> None:
    bid = await repository.upsert_blogger("Test", "https://t.me/test")
    await repository.insert_post(
        PostInput(
            blogger_id=bid,
            message_id=1,
            timestamp=datetime.now(timezone.utc),
            final_llm_summary="ok",
            sentiment_score=0.3,
            importance_score=0.6,
            tickers=[TickerMention(symbol="SBER", mention_source="dictionary")],
        )
    )

    resp = api_client.get("/sentiment", params={"hours": 3})
    assert resp.status_code == 200
    body = resp.json()
    assert body["posts_count"] == 1
    assert body["avg_sentiment_score"] is not None


def test_tickers_endpoint(api_client) -> None:
    resp = api_client.get("/tickers")
    assert resp.status_code == 200
    items = resp.json()["items"]
    symbols = {item["symbol"] for item in items}
    assert {"SBER", "GAZP", "LKOH"}.issubset(symbols)
