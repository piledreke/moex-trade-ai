"""Build the final summary used by the trading agent.

We always have a deterministic fallback that strips links/emoji and joins the
text + audio transcript + vision description. If a Polza LLM client is wired in
and enabled, we replace the fallback with an LLM-generated summary.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.processing.prompts import SUMMARY_PROMPT_TEMPLATE
from app.utils.text import normalize_whitespace, strip_emojis, strip_links

logger = logging.getLogger(__name__)


class PostProcessingPayload(BaseModel):
    channel_name: str
    timestamp: datetime
    raw_text: str | None = None
    transcribed_audio_text: str | None = None
    vision_analysis_text: str | None = None
    tickers: list[str] = Field(default_factory=list)


class SummaryResult(BaseModel):
    final_llm_summary: str
    sentiment_score: float | None = None
    importance_score: float | None = None


def deterministic_summary(payload: PostProcessingPayload, max_len: int = 1200) -> str:
    parts: list[str] = []
    raw = normalize_whitespace(strip_emojis(strip_links(payload.raw_text or "")))
    if raw:
        parts.append(raw)
    if payload.transcribed_audio_text:
        clean = normalize_whitespace(payload.transcribed_audio_text)
        if clean:
            parts.append(f"[аудио] {clean}")
    if payload.vision_analysis_text:
        clean = normalize_whitespace(payload.vision_analysis_text)
        if clean:
            parts.append(f"[график] {clean}")
    body = " ".join(parts).strip()
    if not body:
        body = "(пустой пост)"

    if payload.tickers:
        body = body + f"\nТикеры: {', '.join(sorted(set(payload.tickers)))}"

    if len(body) > max_len:
        body = body[: max_len - 1].rstrip() + "…"

    return body


class PostSummarizer:
    def __init__(self, llm_summarize: Any | None = None) -> None:
        """``llm_summarize`` is an optional async callable ``(prompt: str) -> str``."""

        self.llm_summarize = llm_summarize

    def build_prompt(self, payload: PostProcessingPayload) -> str:
        return SUMMARY_PROMPT_TEMPLATE.format(
            channel_name=payload.channel_name,
            timestamp=payload.timestamp.isoformat(),
            raw_text=(payload.raw_text or "").strip() or "(нет)",
            transcribed_audio_text=(payload.transcribed_audio_text or "").strip() or "(нет)",
            vision_analysis_text=(payload.vision_analysis_text or "").strip() or "(нет)",
            tickers=", ".join(payload.tickers) if payload.tickers else "(нет)",
        )

    async def summarize(self, payload: PostProcessingPayload) -> SummaryResult:
        deterministic = deterministic_summary(payload)
        if self.llm_summarize is None:
            return SummaryResult(final_llm_summary=deterministic)
        try:
            prompt = self.build_prompt(payload)
            llm_text = await self.llm_summarize(prompt)
        except Exception as exc:  # noqa: BLE001
            logger.warning("summary_llm_failed", extra={"error": str(exc)})
            return SummaryResult(final_llm_summary=deterministic)

        text = (llm_text or "").strip()
        if not text:
            return SummaryResult(final_llm_summary=deterministic)
        text = re.sub(r"\s+\n", "\n", text)
        return SummaryResult(final_llm_summary=text)
