"""FastAPI HTTP server.

Routes are thin: they validate JSON, call the corresponding service method on
:class:`app.strategy.advisor.TechnicalAdvisor` and return the result. Strategy
logic never lives inside route handlers.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.api.schemas import AnomalyOut, HealthResponse
from app.clients.arena_client import ArenagoClient
from app.config import Settings, get_settings
from app.logging_config import get_logger, setup_logging
from app.storage.db import get_database
from app.storage.repository import Repository
from app.features.feature_builder import FeatureBuilder
from app.features.market_context import build_market_context
from app.strategy.advisor import TechnicalAdvisor
from app.strategy.recommendation import AdviceRequest, AdviceResponse
from app.ingestion.candle_preflight import read_preflight_status

_LOG = get_logger(__name__)


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(level=settings.log_level, json_output=settings.log_json)

    db = get_database(settings)
    repo = Repository(db)
    arena_client = ArenagoClient(settings) if settings.has_arenago_token else None
    advisor = TechnicalAdvisor(repo=repo, settings=settings, arena_client=arena_client)
    feature_builder = FeatureBuilder(repo)
    calendar = None

    def _calendar():
        nonlocal calendar
        if calendar is None:
            from app.calendar.trading_calendar import TradingCalendarService
            from app.clients.moex_client import MoexClient

            calendar = TradingCalendarService(repo, MoexClient(settings), settings)
        return calendar

    app = FastAPI(
        title="MOEX Technical Advisor",
        description="Advisory-only technical agent for MOEX intraday long/short trading.",
        version="0.1.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    # ------------------------------------------------------------------
    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        db_ok = db.healthcheck()
        preflight = read_preflight_status(repo)
        preflight_ok = bool(preflight.get("ok", True))
        overall = "ok" if db_ok and preflight_ok else "degraded"
        return HealthResponse(
            status=overall,
            timestamp=datetime.utcnow(),
            db_ok=db_ok,
            db_size_bytes=db.size_bytes(),
            moex_token=settings.has_moex_token,
            polza_token=settings.has_polza_token,
            arenago_token=settings.has_arenago_token,
            universe_size=len(settings.universe),
            last_ingestion_age_sec=repo.last_ingestion_age(),
            strategy_version=settings.strategy_version,
            candle_preflight_ok=preflight_ok,
            candle_preflight_status=preflight.get("status"),
            candle_preflight_message=preflight.get("message"),
        )

    # ------------------------------------------------------------------
    @app.get("/recommendations")
    def list_recommendations() -> List[Dict[str, Any]]:
        return repo.get_latest_recommendations()

    @app.get("/recommendations/{secid}")
    def get_recommendation(secid: str) -> Dict[str, Any]:
        secid = secid.upper()
        rec = repo.get_latest_recommendation(secid)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"no recommendation for {secid}")
        return rec

    # ------------------------------------------------------------------
    @app.post("/advice", response_model=AdviceResponse)
    def post_advice(payload: AdviceRequest) -> AdviceResponse:
        if payload.secid not in set(settings.universe):
            raise HTTPException(
                status_code=400,
                detail=f"secid {payload.secid} is not in configured UNIVERSE",
            )
        try:
            return advisor.get_advice(payload)
        except Exception as exc:  # pragma: no cover
            _LOG.error("advice_failed", extra={"secid": payload.secid, "error": str(exc)})
            raise HTTPException(status_code=500, detail=f"advice failure: {exc}") from exc

    # ------------------------------------------------------------------
    @app.get("/anomalies", response_model=List[AnomalyOut])
    def list_anomalies(limit: int = 100) -> List[AnomalyOut]:
        rows = repo.get_recent_anomalies(limit=max(1, min(limit, 1000)))
        return [AnomalyOut(**r) for r in rows]

    @app.get("/features/batch")
    def get_features_batch(secids: str = "", live: int = 0) -> Dict[str, Any]:
        tickers = [s.strip().upper() for s in secids.split(",") if s.strip()]
        if not tickers:
            tickers = list(settings.universe)
        out: Dict[str, Any] = {}
        for secid in tickers:
            if live:
                out[secid] = feature_builder.build(secid).as_dict()
            else:
                f = repo.get_latest_features(secid)
                if f is None:
                    bundle = feature_builder.build(secid)
                    out[secid] = bundle.as_dict()
                else:
                    out[secid] = f
        return {"items": out, "count": len(out)}

    @app.get("/features/{secid}")
    def get_features(secid: str, live: int = 0) -> Dict[str, Any]:
        secid = secid.upper()
        if live:
            bundle = feature_builder.build(secid)
            return bundle.as_dict()
        f = repo.get_latest_features(secid)
        if f is None:
            bundle = feature_builder.build(secid)
            payload = bundle.as_dict()
            try:
                repo.save_features(
                    secid=secid,
                    ts=bundle.ts,
                    feature_version=bundle.feature_version,
                    features=payload,
                )
            except Exception:
                pass
            return payload
        return f

    @app.get("/candles/{secid}")
    def get_candles(
        secid: str,
        interval: int = 10,
        trading_days: int = 10,
        limit: int = 500,
    ) -> Dict[str, Any]:
        secid = secid.upper()
        if interval not in settings.candle_intervals:
            raise HTTPException(status_code=400, detail=f"unsupported interval {interval}")
        df = repo.get_intraday_candles_df(
            secid,
            limit=max(1, min(limit, 2000)),
            interval_min=interval,
        )
        rows = []
        if not df.empty:
            for _, row in df.iterrows():
                begin = row.get("begin")
                rows.append(
                    {
                        "begin": begin.isoformat() if hasattr(begin, "isoformat") else str(begin),
                        "open": row.get("open"),
                        "high": row.get("high"),
                        "low": row.get("low"),
                        "close": row.get("close"),
                        "volume": row.get("volume"),
                        "value": row.get("value"),
                        "interval_min": row.get("interval_min"),
                    }
                )
        return {
            "secid": secid,
            "interval": interval,
            "trading_days": trading_days,
            "count": len(rows),
            "candles": rows,
        }

    @app.get("/market/context")
    def market_context() -> Dict[str, Any]:
        return build_market_context(repo, settings, _calendar())

    # ------------------------------------------------------------------
    @app.get("/")
    def root() -> Dict[str, Any]:
        return {
            "service": "moex-tech-agent",
            "strategy_version": settings.strategy_version,
            "universe_size": len(settings.universe),
            "advisory_only": True,
            "places_trades": False,
        }

    return app


def run_server(host: Optional[str] = None, port: Optional[int] = None) -> None:
    import uvicorn

    settings = get_settings()
    setup_logging(level=settings.log_level, json_output=settings.log_json)
    uvicorn.run(
        create_app(settings),
        host=host or settings.http_host,
        port=int(port or settings.http_port),
        log_level=settings.log_level.lower(),
    )
