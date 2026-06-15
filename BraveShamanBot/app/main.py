"""CLI entrypoint: ``python -m app.main {run,serve,doctor,cleanup,backfill}``."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys
from typing import Any

from app.config import settings
from app.logging_config import setup_logging
from app.processing.ticker_extractor import TICKERS

logger = logging.getLogger(__name__)


# ---------------- helpers ----------------


async def _open_repository():
    from app.storage.db import Database
    from app.storage.repository import NewsRepository

    db = Database(settings.db_path)
    await db.connect()
    repo = NewsRepository(db)
    await repo.seed_tickers(TICKERS)
    return db, repo


def _build_processor(repo, polza):
    from app.processing.filter import FinancialPostFilter
    from app.processing.sentiment import SentimentScorer
    from app.processing.summarizer import PostSummarizer
    from app.processing.ticker_extractor import TICKER_ALIASES, TickerExtractor
    from app.telegram.handlers import MessageProcessor
    from app.telegram.media import MediaProcessor

    extractor = TickerExtractor(
        universe=settings.universe_set,
        aliases=TICKER_ALIASES,
    )

    llm_classifier = None
    llm_sentiment = None
    llm_summary = None
    if polza is not None and not settings.enable_polza_mock:
        llm_classifier = polza.classify_financial
        llm_sentiment = lambda text: _sentiment_score(polza, text)  # noqa: E731
        llm_summary = polza.summarize_post

    filt = FinancialPostFilter(extractor, llm_classifier=llm_classifier)
    summarizer = PostSummarizer(llm_summarize=llm_summary)
    sentiment = SentimentScorer(llm_scorer=llm_sentiment)
    media_processor = MediaProcessor(polza=polza)

    return MessageProcessor(
        repository=repo,
        ticker_extractor=extractor,
        financial_filter=filt,
        summarizer=summarizer,
        sentiment=sentiment,
        media_processor=media_processor,
        polza=polza,
    )


async def _sentiment_score(polza, text):
    result = await polza.classify_sentiment(text)
    return result.score


# ---------------- commands ----------------


async def cmd_run(args: argparse.Namespace) -> int:
    setup_logging()
    logger.info(
        "service_start",
        extra={
            "version": "0.1.0",
            "enable_http": settings.enable_http,
            "enable_telegram": settings.enable_telegram,
            "polza_mock": settings.enable_polza_mock,
            "db_path": str(settings.db_path),
        },
    )

    from app.clients.polza_client import PolzaClient
    from app.telegram.media import clean_tmp_dir

    removed = clean_tmp_dir()
    if removed:
        logger.info("media_tmp_pre_cleanup", extra={"removed": removed})

    db, repo = await _open_repository()
    polza = PolzaClient()
    await polza.start()

    scheduler = None
    api_server = None
    api_task = None
    tg_client = None

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler

        from app.jobs.cleanup import schedule_cleanup

        scheduler = AsyncIOScheduler(timezone="UTC")
        schedule_cleanup(scheduler, repo)
        scheduler.start()

        if settings.enable_http:
            from app.api.server import create_app

            app = create_app(repository=repo, database=db, own_db=False)
            api_task = asyncio.create_task(_run_uvicorn(app, host=settings.http_host, port=settings.http_port))

        if settings.enable_telegram:
            from app.telegram.client import build_client, ensure_authorized, resolve_channels
            from app.telegram.handlers import register_handlers

            processor = _build_processor(repo, polza)
            tg_client = build_client(session_dir=settings.db_path.parent)
            await ensure_authorized(tg_client)
            entities = await resolve_channels(tg_client, settings.channels_list)
            if not entities:
                logger.warning("telegram_no_channels_configured")
            else:
                for entity in entities:
                    try:
                        from app.telegram.client import channel_title, channel_url

                        await repo.upsert_blogger(
                            channel_name=channel_title(entity),
                            channel_url=channel_url(entity),
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("blogger_seed_failed", extra={"error": str(exc)})
                register_handlers(tg_client, processor, entities)
                logger.info(
                    "telegram_listening",
                    extra={"channels": [str(getattr(e, "id", "?")) for e in entities]},
                )

        await stop_event.wait()
        logger.info("service_shutdown_signal")
        return 0
    finally:
        if scheduler is not None:
            try:
                scheduler.shutdown(wait=False)
            except Exception:
                pass
        if api_task is not None:
            api_task.cancel()
            try:
                await api_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if tg_client is not None:
            try:
                await tg_client.disconnect()
            except Exception:
                pass
        await polza.close()
        await db.close()
        logger.info("service_shutdown_complete")


async def _run_uvicorn(app, host: str, port: int) -> None:
    import uvicorn

    config = uvicorn.Config(app=app, host=host, port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    logger.info("http_starting", extra={"host": host, "port": port})
    await server.serve()


async def cmd_serve(args: argparse.Namespace) -> int:
    setup_logging()
    logger.info("service_serve_only_start", extra={"db_path": str(settings.db_path)})
    from app.api.server import create_app

    app = create_app()
    await _run_uvicorn(app, host=settings.http_host, port=settings.http_port)
    return 0


async def cmd_doctor(args: argparse.Namespace) -> int:
    setup_logging(level="INFO")
    report: dict[str, Any] = {
        "ok": True,
        "checks": {},
    }

    # env checks
    report["checks"]["telegram_credentials"] = {
        "api_id_set": bool(settings.telegram_api_id),
        "api_hash_set": bool(settings.telegram_api_hash),
        "channels_configured": len(settings.channels_list),
    }
    report["checks"]["polza"] = {
        "mock_enabled": settings.enable_polza_mock,
        "api_key_set": bool(settings.polza_api_key),
        "base_url": settings.polza_base_url,
    }

    report["checks"]["composite"] = {
        "use_composite_llm": settings.use_composite_llm,
        "composite_fallback_legacy": settings.composite_fallback_legacy,
    }

    # SQLite check
    db_ok = True
    fts_enabled = False
    signals_count = 0
    post_signals_table_ok = False
    try:
        db, repo = await _open_repository()
        try:
            fts_enabled = db.fts_enabled
            await repo.posts_count()
            post_signals_table_ok = await repo.post_signals_table_ok()
            signals_count = await repo.signals_count()
            if not post_signals_table_ok:
                report["ok"] = False
        finally:
            await db.close()
    except Exception as exc:  # noqa: BLE001
        db_ok = False
        report["ok"] = False
        report["checks"]["db_error"] = str(exc)
    report["checks"]["db"] = {
        "ok": db_ok,
        "path": str(settings.db_path),
        "fts_enabled": fts_enabled,
        "post_signals_table_ok": post_signals_table_ok,
        "signals_count": max(0, signals_count),
    }

    # tmp dir writable
    tmp_ok = True
    try:
        tmp_dir = settings.media_tmp_dir
        tmp_dir.mkdir(parents=True, exist_ok=True)
        probe = tmp_dir / ".doctor_probe"
        probe.write_text("ok")
        probe.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        tmp_ok = False
        report["ok"] = False
        report["checks"]["tmp_error"] = str(exc)
    report["checks"]["media_tmp"] = {"ok": tmp_ok, "path": str(settings.media_tmp_dir)}

    # ffmpeg
    import shutil as _shutil

    report["checks"]["ffmpeg"] = {"available": bool(_shutil.which("ffmpeg"))}

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


async def cmd_cleanup(args: argparse.Namespace) -> int:
    setup_logging()
    from app.jobs.cleanup import run_cleanup

    db, repo = await _open_repository()
    try:
        result = await run_cleanup(repo, retention_days=args.retention_days)
        print(json.dumps({"deleted_posts": result.deleted_posts, "vacuum_ok": result.vacuum_ok}))
    finally:
        await db.close()
    return 0


async def cmd_backfill(args: argparse.Namespace) -> int:
    setup_logging()
    if not settings.enable_telegram:
        logger.warning("backfill_telegram_disabled")
        return 0

    from app.clients.polza_client import PolzaClient
    from app.telegram.client import build_client, ensure_authorized, resolve_channels
    from app.telegram.handlers import backfill_history

    db, repo = await _open_repository()
    polza = PolzaClient()
    await polza.start()
    tg_client = build_client(session_dir=settings.db_path.parent)
    try:
        await ensure_authorized(tg_client)
        entities = await resolve_channels(tg_client, settings.channels_list)
        for entity in entities:
            try:
                from app.telegram.client import channel_title, channel_url

                await repo.upsert_blogger(channel_title(entity), channel_url(entity))
            except Exception as exc:  # noqa: BLE001
                logger.warning("backfill_blogger_seed_failed", extra={"error": str(exc)})
        processor = _build_processor(repo, polza)
        stored = await backfill_history(tg_client, processor, entities, hours=args.hours)
        print(json.dumps({"stored": stored, "hours": args.hours}))
    finally:
        try:
            await tg_client.disconnect()
        except Exception:
            pass
        await polza.close()
        await db.close()
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="telegram-news-parser")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("run", help="Run telegram listener + HTTP API + cleanup scheduler")
    sub.add_parser("serve", help="Run HTTP API only")
    sub.add_parser("doctor", help="Validate env, DB, tmp dir, ffmpeg, FTS5")

    p_cleanup = sub.add_parser("cleanup", help="Run cleanup job once")
    p_cleanup.add_argument("--retention-days", type=int, default=None)

    p_backfill = sub.add_parser("backfill", help="Pull recent N hours of history")
    p_backfill.add_argument("--hours", type=int, default=24)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    handler = {
        "run": cmd_run,
        "serve": cmd_serve,
        "doctor": cmd_doctor,
        "cleanup": cmd_cleanup,
        "backfill": cmd_backfill,
    }.get(args.cmd)
    if handler is None:
        parser.print_help()
        return 2
    try:
        return asyncio.run(handler(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
