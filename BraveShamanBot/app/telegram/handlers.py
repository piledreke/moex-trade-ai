"""Telegram event handlers: new message -> processing pipeline -> SQLite."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Iterable

from app.clients.polza_client import PolzaClient
from app.config import settings
from app.processing.composite import (
    COMPOSITE_PROMPT_VERSION,
    analysis_to_signals,
    build_composite_user_prompt,
    filter_to_universe,
    merge_ticker_mentions,
    parse_composite_llm_json,
)
from app.processing.filter import FinancialPostFilter
from app.processing.prefilter import composite_budget_prefilter, composite_should_skip
from app.processing.sentiment import SentimentScorer
from app.processing.summarizer import (
    PostProcessingPayload,
    PostSummarizer,
    deterministic_summary,
)
from app.processing.ticker_extractor import TickerExtractor
from app.storage.models import PostInput
from app.storage.repository import NewsRepository
from app.telegram.client import channel_title, channel_url
from app.telegram.media import MediaProcessor

logger = logging.getLogger(__name__)


class MessageProcessor:
    """Pure pipeline: takes a Telethon message-like object and persists it."""

    def __init__(
        self,
        repository: NewsRepository,
        ticker_extractor: TickerExtractor,
        financial_filter: FinancialPostFilter,
        summarizer: PostSummarizer,
        sentiment: SentimentScorer,
        media_processor: MediaProcessor,
        polza: PolzaClient | None = None,
    ) -> None:
        self.repository = repository
        self.ticker_extractor = ticker_extractor
        self.financial_filter = financial_filter
        self.summarizer = summarizer
        self.sentiment = sentiment
        self.media_processor = media_processor
        self.polza = polza
        self._llm_ticker_fallback = (
            polza.extract_tickers_llm if polza and not settings.enable_polza_mock else None
        )

    async def process_message(self, message: Any, chat_entity: Any | None = None) -> bool:
        """Process a single Telegram message. Returns True if a post was stored."""

        chat = chat_entity or await message.get_chat()
        name = channel_title(chat)
        url = channel_url(chat)
        message_id = int(getattr(message, "id", 0))
        timestamp = _message_timestamp(message)

        try:
            blogger_id = await self.repository.upsert_blogger(channel_name=name, channel_url=url)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "blogger_upsert_failed",
                extra={"channel": name, "error": str(exc)},
            )
            return False

        if await self.repository.post_exists(blogger_id, message_id):
            logger.debug(
                "post_already_present", extra={"blogger_id": blogger_id, "message_id": message_id}
            )
            return False

        raw_text: str = (getattr(message, "message", None) or getattr(message, "text", None) or "").strip()
        has_audio, has_video, has_photo = _detect_media_kinds(message)
        has_media = has_audio or has_video or has_photo

        use_comp = bool(settings.use_composite_llm and self.polza is not None)

        if use_comp:
            bd = composite_budget_prefilter(self.financial_filter, raw_text or None, has_media)
            skipped = composite_should_skip(bd)
            logger.info(
                "composite_budget_prefilter",
                extra={
                    "channel": name,
                    "message_id": message_id,
                    "is_financial_candidate": not skipped,
                    "reason": bd.reason,
                    "has_media": has_media,
                },
            )
            if skipped:
                return False
        else:
            decision = await self.financial_filter.is_financial_post(
                raw_text, channel_name=name, has_media=has_media
            )
            logger.info(
                "post_filter_decision",
                extra={
                    "channel": name,
                    "message_id": message_id,
                    "is_financial": decision.is_financial,
                    "reason": decision.reason,
                    "used_llm": decision.used_llm,
                    "has_media": has_media,
                },
            )
            if not decision.is_financial:
                return False

        transcribed_audio_text: str | None = None
        vision_analysis_text: str | None = None
        processing_status = "processed"
        processing_error: str | None = None

        if has_media:
            kind = "voice" if has_audio else ("video" if has_video else "photo")
            try:

                async def _download(target_path):
                    return await message.download_media(file=str(target_path))

                stt, vision = await self.media_processor.process_message_media(
                    download_cb=_download, media_kind=kind
                )
                transcribed_audio_text = stt
                vision_analysis_text = vision
            except Exception as exc:  # noqa: BLE001
                processing_status = "partial"
                processing_error = f"media: {exc!s}"[:240]
                logger.warning(
                    "media_pipeline_error",
                    extra={"channel": name, "message_id": message_id, "error": str(exc)},
                )

        combined_text = "\n".join(
            part for part in (raw_text, transcribed_audio_text, vision_analysis_text) if part
        )

        if not combined_text.strip():
            logger.info(
                "post_skipped_empty_combined",
                extra={"channel": name, "message_id": message_id},
            )
            return False

        universe = settings.universe_set

        source_url = _message_source_url(message, chat)

        if use_comp:
            prompt = build_composite_user_prompt(
                name,
                timestamp,
                raw_text or None,
                transcribed_audio_text,
                vision_analysis_text,
                universe=frozenset(universe),
            )
            analysis = None
            try:
                raw_json = await self.polza.composite_analyze(prompt)  # type: ignore[union-attr]
                analysis = parse_composite_llm_json(raw_json)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "composite_pipeline_failed",
                    extra={"channel": name, "message_id": message_id, "error": str(exc)},
                )
                if settings.composite_fallback_legacy:
                    second = self.financial_filter.heuristic(raw_text, has_media=has_media)
                    if not second.is_financial:
                        return False
                    return await self._legacy_finalize(
                        blogger_id=blogger_id,
                        message_id=message_id,
                        timestamp=timestamp,
                        name=name,
                        raw_text=raw_text,
                        transcribed_audio_text=transcribed_audio_text,
                        vision_analysis_text=vision_analysis_text,
                        combined_text=combined_text,
                        has_audio=has_audio,
                        has_video=has_video,
                        has_photo=has_photo,
                        processing_status=processing_status,
                        processing_error=processing_error,
                        message=message,
                        chat=chat,
                        composite_error=str(exc),
                    )
                return False

            assert analysis is not None
            if not analysis.is_financial:
                logger.info(
                    "composite_not_financial",
                    extra={
                        "channel": name,
                        "message_id": message_id,
                        "post_type": analysis.post_type,
                    },
                )
                return False

            filtered_llm_symbols = filter_to_universe(analysis.tickers or [], universe)
            merged_tickers = merge_ticker_mentions(
                self.ticker_extractor.extract_local(combined_text).mentions,
                filtered_llm_symbols,
                universe,
            )
            signals = analysis_to_signals(analysis, universe)

            summary_body = analysis.summary.strip() or deterministic_summary(
                PostProcessingPayload(
                    channel_name=name,
                    timestamp=timestamp,
                    raw_text=raw_text or None,
                    transcribed_audio_text=transcribed_audio_text,
                    vision_analysis_text=vision_analysis_text,
                    tickers=[m.symbol for m in merged_tickers],
                )
            )
            heuristic_fallback = self.sentiment.heuristic(combined_text, tickers_count=len(merged_tickers))
            sentiment_val = (
                analysis.sentiment_score
                if analysis.sentiment_score is not None
                else heuristic_fallback.score
            )
            importance_val = (
                analysis.importance_score
                if analysis.importance_score is not None
                else heuristic_fallback.importance
            )

            meta_bits: list[str] = []
            if analysis.manipulation_risk is not None:
                meta_bits.append(f"[manipulation_risk={analysis.manipulation_risk:.2f}]")
            if analysis.post_type:
                meta_bits.append(f"[post_type={analysis.post_type}]")
            composite_prefix = ""
            if meta_bits:
                composite_prefix = " ".join(meta_bits) + "\n\n"
            final_summary = composite_prefix + summary_body

            post = PostInput(
                blogger_id=blogger_id,
                message_id=message_id,
                timestamp=timestamp,
                raw_text=raw_text or None,
                transcribed_audio_text=transcribed_audio_text,
                vision_analysis_text=vision_analysis_text,
                final_llm_summary=final_summary,
                is_financial=True,
                sentiment_score=sentiment_val,
                importance_score=importance_val,
                source_url=source_url,
                has_audio=has_audio,
                has_video=has_video,
                has_photo=has_photo,
                processing_status=processing_status,
                processing_error=processing_error,
                tickers=merged_tickers,
                signals=signals,
            )
            logger.info(
                "composite_analysis_ok",
                extra={
                    "channel": name,
                    "message_id": message_id,
                    "prompt_version": COMPOSITE_PROMPT_VERSION,
                    "signals": len(signals),
                    "tickers": [m.symbol for m in merged_tickers],
                },
            )
            ticker_symbols = [m.symbol for m in merged_tickers]
            return await self._persist(name, post, ticker_symbols, sentiment_val, importance_val)

        return await self._legacy_finalize(
            blogger_id=blogger_id,
            message_id=message_id,
            timestamp=timestamp,
            name=name,
            raw_text=raw_text,
            transcribed_audio_text=transcribed_audio_text,
            vision_analysis_text=vision_analysis_text,
            combined_text=combined_text,
            has_audio=has_audio,
            has_video=has_video,
            has_photo=has_photo,
            processing_status=processing_status,
            processing_error=processing_error,
            message=message,
            chat=chat,
            composite_error=None,
        )

    async def _legacy_finalize(
        self,
        blogger_id: int,
        message_id: int,
        timestamp: datetime,
        name: str,
        raw_text: str,
        transcribed_audio_text: str | None,
        vision_analysis_text: str | None,
        combined_text: str,
        has_audio: bool,
        has_video: bool,
        has_photo: bool,
        processing_status: str,
        processing_error: str | None,
        message: Any,
        chat: Any,
        composite_error: str | None,
    ) -> bool:
        ticker_result = await self.ticker_extractor.extract(
            combined_text, llm_fallback=self._llm_ticker_fallback
        )

        payload = PostProcessingPayload(
            channel_name=name,
            timestamp=timestamp,
            raw_text=raw_text or None,
            transcribed_audio_text=transcribed_audio_text,
            vision_analysis_text=vision_analysis_text,
            tickers=ticker_result.symbols,
        )
        summary = await self.summarizer.summarize(payload)
        sentiment_result = await self.sentiment.score(combined_text, tickers_count=len(ticker_result.symbols))

        header = ""
        if composite_error:
            header = f"[legacy_fallback composite_error={composite_error[:160]}]\n\n"

        post = PostInput(
            blogger_id=blogger_id,
            message_id=message_id,
            timestamp=timestamp,
            raw_text=raw_text or None,
            transcribed_audio_text=transcribed_audio_text,
            vision_analysis_text=vision_analysis_text,
            final_llm_summary=header + summary.final_llm_summary,
            is_financial=True,
            sentiment_score=sentiment_result.score,
            importance_score=sentiment_result.importance,
            source_url=_message_source_url(message, chat),
            has_audio=has_audio,
            has_video=has_video,
            has_photo=has_photo,
            processing_status=processing_status,
            processing_error=processing_error,
            tickers=ticker_result.mentions,
            signals=[],
        )
        return await self._persist(name, post, ticker_result.symbols, sentiment_result.score, sentiment_result.importance)

    async def _persist(
        self,
        channel_name: str,
        post: PostInput,
        ticker_symbols_for_log: list[str],
        sentiment: float | None,
        importance: float | None,
    ) -> bool:
        post_id = await self.repository.insert_post(post)
        if post_id is None:
            logger.info(
                "post_already_present_on_insert",
                extra={"blogger_id": post.blogger_id, "message_id": post.message_id},
            )
            return False
        logger.info(
            "post_stored",
            extra={
                "post_id": post_id,
                "channel": channel_name,
                "message_id": post.message_id,
                "tickers": ticker_symbols_for_log,
                "sentiment": sentiment,
                "importance": importance,
                "signals": len(post.signals),
                "composite": settings.use_composite_llm,
                "has_audio": post.has_audio,
                "has_video": post.has_video,
                "has_photo": post.has_photo,
            },
        )
        return True


def _message_timestamp(message: Any) -> datetime:
    raw = getattr(message, "date", None)
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _detect_media_kinds(message: Any) -> tuple[bool, bool, bool]:
    photo = bool(getattr(message, "photo", None))
    video = bool(getattr(message, "video", None) or getattr(message, "video_note", None))
    audio = bool(getattr(message, "voice", None) or getattr(message, "audio", None))
    return audio, video, photo


def _message_source_url(message: Any, chat: Any) -> str | None:
    username = getattr(chat, "username", None)
    message_id_val = getattr(message, "id", None)
    if not message_id_val:
        return None
    if username:
        return f"https://t.me/{username}/{message_id_val}"
    chat_id = getattr(chat, "id", None)
    if chat_id is not None:
        return f"https://t.me/c/{chat_id}/{message_id_val}"
    return None


def register_handlers(
    client: Any,
    processor: MessageProcessor,
    channel_entities: Iterable[Any],
) -> None:
    """Wire a Telethon NewMessage handler restricted to the chosen channels."""

    try:
        from telethon import events  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("Telethon is required to register handlers") from exc

    entities_by_id = {int(getattr(e, "id", 0)): e for e in channel_entities}

    @client.on(events.NewMessage(chats=list(entities_by_id.values())))
    async def _on_new_message(event):  # noqa: D401
        try:
            chat = await event.get_chat()
            await processor.process_message(event.message, chat_entity=chat)
        except Exception as exc:  # noqa: BLE001
            logger.exception("telegram_handler_failed", extra={"error": str(exc)})

    logger.info(
        "telegram_handlers_registered",
        extra={"channels_count": len(entities_by_id)},
    )


async def backfill_history(
    client: Any,
    processor: MessageProcessor,
    channel_entities: Iterable[Any],
    hours: int,
) -> int:
    """Pull recent history for each channel. Best-effort; logs failures.

    Iterates newest-first and breaks as soon as we cross the cutoff — that's
    both correct and O(messages_in_window) instead of O(channel_history).
    """

    from datetime import timedelta

    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, int(hours)))
    total = 0
    for entity in channel_entities:
        seen = 0
        stored = 0
        try:
            async for msg in client.iter_messages(entity, limit=None):
                ts = _message_timestamp(msg)
                if ts < cutoff:
                    break
                seen += 1
                try:
                    if await processor.process_message(msg, chat_entity=entity):
                        stored += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "backfill_message_failed",
                        extra={"channel": channel_title(entity), "error": str(exc)},
                    )
                await asyncio.sleep(0)
            total += stored
            logger.info(
                "backfill_channel_done",
                extra={
                    "channel": channel_title(entity),
                    "seen": seen,
                    "stored": stored,
                    "hours": hours,
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "backfill_channel_failed",
                extra={"channel": channel_title(entity), "error": str(exc)},
            )
    return total
