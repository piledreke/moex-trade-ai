"""FastAPI surface for the trading agent."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Query

from app.api.schemas import (
    BloggerInfo,
    BloggersResponse,
    HealthResponse,
    RecentNewsResponse,
    RecentSignalsResponse,
    SearchResponse,
    SentimentResponse,
    TickerInfo,
    TickersResponse,
)
from app.config import settings
from app.processing.ticker_extractor import TICKERS
from app.retriever.data_retriever import DataRetriever
from app.storage.db import Database
from app.storage.repository import NewsRepository

logger = logging.getLogger(__name__)


def create_app(
    repository: NewsRepository | None = None,
    database: Database | None = None,
    own_db: bool = False,
) -> FastAPI:
    """Build the FastAPI app.

    When called inside ``run`` we pass the already-open repository/database,
    so the HTTP layer and the Telegram listener share a single connection.

    When called as a standalone ``serve`` process we open our own DB.
    """

    state = {
        "repository": repository,
        "database": database,
        "own_db": own_db,
    }

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if state["repository"] is None:
            db = Database(settings.db_path)
            await db.connect()
            repo = NewsRepository(db)
            await repo.seed_tickers(TICKERS)
            state["database"] = db
            state["repository"] = repo
            state["own_db"] = True
            logger.info("api_opened_db", extra={"db_path": str(settings.db_path)})
        yield
        if state["own_db"] and state["database"] is not None:
            await state["database"].close()

    app = FastAPI(title="telegram-news-parser", version="0.1.0", lifespan=lifespan)

    def _retriever() -> DataRetriever:
        repo = state["repository"]
        if repo is None:
            raise HTTPException(status_code=503, detail="db_not_ready")
        return DataRetriever(repo)

    def _repo() -> NewsRepository:
        repo = state["repository"]
        if repo is None:
            raise HTTPException(status_code=503, detail="db_not_ready")
        return repo

    def _db() -> Database | None:
        return state["database"]

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        db = _db()
        repo = state["repository"]
        db_ok = db is not None and db._conn is not None
        posts_count = 0
        signals_count = 0
        post_signals_table_ok = False
        last_ts = None
        if repo is not None:
            try:
                posts_count = await repo.posts_count()
                signals_count = await repo.signals_count()
                post_signals_table_ok = await repo.post_signals_table_ok()
                last_ts = await repo.last_post_timestamp()
            except Exception as exc:  # noqa: BLE001
                logger.warning("health_query_failed", extra={"error": str(exc)})
                db_ok = False
        return HealthResponse(
            status="ok" if db_ok else "degraded",
            db_ok=db_ok,
            fts_enabled=bool(db.fts_enabled) if db else False,
            telegram_enabled=settings.enable_telegram,
            polza_mock=settings.enable_polza_mock,
            posts_count=posts_count,
            signals_count=max(0, signals_count),
            post_signals_table_ok=post_signals_table_ok,
            use_composite_llm=settings.use_composite_llm,
            composite_fallback_legacy=settings.composite_fallback_legacy,
            last_post_timestamp=last_ts,
        )

    @app.get("/news/recent", response_model=RecentNewsResponse)
    async def recent_news(
        ticker: str = Query(..., min_length=1, max_length=10),
        hours: int = Query(3, ge=1, le=24 * 30),
    ) -> RecentNewsResponse:
        symbol = ticker.strip().upper()
        if symbol not in settings.universe_set:
            raise HTTPException(status_code=400, detail=f"ticker_not_in_universe: {symbol}")
        items = await _retriever().get_recent_news(symbol, hours=hours)
        return RecentNewsResponse(ticker=symbol, hours=hours, items=items)

    @app.get("/sentiment", response_model=SentimentResponse)
    async def sentiment(hours: int = Query(3, ge=1, le=24 * 30)) -> SentimentResponse:
        result = await _retriever().get_market_sentiment(hours=hours)
        return SentimentResponse(**result.model_dump())

    @app.get("/search", response_model=SearchResponse)
    async def search(
        q: str = Query(..., min_length=1, max_length=200),
        hours: int = Query(24, ge=1, le=24 * 30),
        limit: int = Query(20, ge=1, le=200),
    ) -> SearchResponse:
        items = await _retriever().search_news(q, hours=hours, limit=limit)
        return SearchResponse(query=q, hours=hours, items=items)

    @app.get("/signals/recent", response_model=RecentSignalsResponse)
    async def recent_signals(
        hours: int = Query(72, ge=1, le=24 * 30),
        limit: int = Query(100, ge=1, le=500),
        ticker: str | None = Query(None, max_length=10),
        action: str | None = Query(
            None,
            description="Comma-separated actions: LONG,SHORT,HOLD,NONE",
            max_length=40,
        ),
        min_confidence: float | None = Query(None, ge=0.0, le=1.0),
        trade_only: bool = Query(
            False,
            description="If true, exclude NONE (no trade idea) signals",
        ),
    ) -> RecentSignalsResponse:
        sym = ticker.strip().upper() if ticker and ticker.strip() else None
        if sym is not None and sym not in settings.universe_set:
            raise HTTPException(status_code=400, detail=f"ticker_not_in_universe: {sym}")
        actions: list[str] | None = None
        if action and action.strip():
            actions = [part.strip().upper() for part in action.split(",") if part.strip()]
            allowed = {"LONG", "SHORT", "HOLD", "NONE"}
            bad = [a for a in actions if a not in allowed]
            if bad:
                raise HTTPException(status_code=400, detail=f"invalid_action: {','.join(bad)}")
        items = await _retriever().get_recent_signals(
            ticker=ticker,
            hours=hours,
            limit=limit,
            actions=actions,
            min_confidence=min_confidence,
            exclude_none=trade_only,
        )
        return RecentSignalsResponse(hours=hours, ticker=sym, limit=limit, items=items)

    @app.get("/tickers", response_model=TickersResponse)
    async def tickers() -> TickersResponse:
        rows = await _repo().list_tickers()
        return TickersResponse(items=[TickerInfo(**row.model_dump()) for row in rows])

    @app.get("/bloggers", response_model=BloggersResponse)
    async def bloggers() -> BloggersResponse:
        rows = await _repo().list_bloggers()
        return BloggersResponse(
            items=[
                BloggerInfo(
                    id=row.id,
                    channel_name=row.channel_name,
                    channel_url=row.channel_url,
                    reputation_score=row.reputation_score,
                )
                for row in rows
            ]
        )

    return app
