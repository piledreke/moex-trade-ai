"""Polza.ai client (mockable).

The client speaks the OpenAI-compatible Polza HTTP API:
- ``chat/completions`` for text / vision (vision passes image as a data URL).
- ``audio/transcriptions`` for speech-to-text.

When ``ENABLE_POLZA_MOCK`` is true (default) we don't touch the network and
return deterministic mock strings — useful for local dev and for tests that
mustn't hit the real API.
"""
from __future__ import annotations

import base64
import logging
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.config import settings
from app.processing.composite import COMPOSITE_SYSTEM_PROMPT, mock_composite_json
from app.processing.prompts import (
    FINANCIAL_FILTER_PROMPT,
    SENTIMENT_PROMPT,
    TICKER_EXTRACTION_PROMPT,
    VISION_PROMPT,
)
from app.utils.retry import retry_async

logger = logging.getLogger(__name__)


@dataclass
class SentimentApiResult:
    score: float


MOCK_STT = "[MOCK STT] В аудио обсуждается динамика акций Сбербанка и Газпрома."
MOCK_VISION = "[MOCK VISION] На графике восходящий тренд, цена выше скользящих средних, виден рост объема."
MOCK_SUMMARY = "[MOCK SUMMARY] Блогер обсуждает динамику нескольких акций MOEX и краткосрочный прогноз."


class PolzaClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        text_model: str | None = None,
        vision_model: str | None = None,
        stt_model: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        mock: bool | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else settings.polza_api_key
        self.base_url = (base_url or settings.polza_base_url).rstrip("/")
        self.text_model = text_model or settings.polza_text_model
        self.vision_model = vision_model or settings.polza_vision_model
        self.stt_model = stt_model or settings.polza_stt_model
        self.timeout = timeout if timeout is not None else settings.polza_timeout_sec
        self.max_retries = max_retries if max_retries is not None else settings.polza_max_retries
        self.mock = settings.enable_polza_mock if mock is None else bool(mock)

        self._client: httpx.AsyncClient | None = None

    # ---------------- lifecycle ----------------

    async def start(self) -> None:
        if self.mock:
            return
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(self.timeout, connect=min(20.0, self.timeout)),
                headers={
                    "Authorization": f"Bearer {self.api_key}" if self.api_key else "",
                    "Accept": "application/json",
                },
            )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "PolzaClient":
        await self.start()
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        await self.close()

    # ---------------- public API ----------------

    async def transcribe_audio(self, file_path: Path) -> str:
        if self.mock:
            return MOCK_STT
        if self._client is None:
            await self.start()
        assert self._client is not None

        async def call() -> str:
            with file_path.open("rb") as fp:
                files = {"file": (file_path.name, fp, "application/octet-stream")}
                data = {"model": self.stt_model, "response_format": "json"}
                resp = await self._client.post("/audio/transcriptions", files=files, data=data)
            resp.raise_for_status()
            payload = resp.json()
            return (payload.get("text") or "").strip()

        return await retry_async(call, attempts=self.max_retries, op_name="polza.transcribe")

    async def analyze_image(self, file_path: Path, prompt: str | None = None) -> str:
        if self.mock:
            return MOCK_VISION
        if self._client is None:
            await self.start()
        assert self._client is not None

        mime, _ = mimetypes.guess_type(file_path.name)
        mime = mime or "image/jpeg"
        with file_path.open("rb") as fp:
            b64 = base64.b64encode(fp.read()).decode("ascii")
        data_url = f"data:{mime};base64,{b64}"

        payload = {
            "model": self.vision_model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt or VISION_PROMPT},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
        }

        async def call() -> str:
            resp = await self._client.post("/chat/completions", json=payload)
            resp.raise_for_status()
            return _extract_chat_text(resp.json())

        return await retry_async(call, attempts=self.max_retries, op_name="polza.vision")

    async def summarize_post(self, prompt: str) -> str:
        if self.mock:
            return MOCK_SUMMARY
        return await self._chat(prompt, op_name="polza.summary")

    async def classify_financial(self, text: str) -> bool:
        if self.mock:
            # Very dumb fallback: don't pretend to be smart in mock mode.
            return True
        prompt = FINANCIAL_FILTER_PROMPT.format(text=text)
        response = (await self._chat(prompt, op_name="polza.filter")).strip().upper()
        return response.startswith("FINANCIAL") and not response.startswith("NOT_FINANCIAL")

    async def classify_sentiment(self, text: str) -> SentimentApiResult:
        if self.mock:
            return SentimentApiResult(score=0.0)
        prompt = SENTIMENT_PROMPT.format(text=text)
        response = await self._chat(prompt, op_name="polza.sentiment")
        try:
            value = float(response.strip().split()[0].replace(",", "."))
        except (ValueError, IndexError):
            value = 0.0
        return SentimentApiResult(score=max(-1.0, min(1.0, value)))

    async def extract_tickers_llm(self, text: str, universe: list[str]) -> list[str]:
        if self.mock:
            return []
        prompt = TICKER_EXTRACTION_PROMPT.format(text=text, universe=", ".join(universe))
        response = await self._chat(prompt, op_name="polza.tickers")
        symbols = [s.strip().upper() for s in response.replace(";", ",").split(",")]
        return [s for s in symbols if s]

    async def composite_analyze(self, user_prompt: str) -> str:
        """Composite LLM classification + tickers + summary + signals (JSON-only)."""

        if self.mock:
            return mock_composite_json()
        if self._client is None:
            await self.start()
        assert self._client is not None

        base_messages = [
            {"role": "system", "content": COMPOSITE_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]
        payloads_ordered: tuple[dict[str, Any], ...] = (
            {
                "model": self.text_model,
                "messages": base_messages,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
            },
            {
                "model": self.text_model,
                "messages": base_messages,
                "temperature": 0.2,
            },
        )

        async def call() -> str:
            last_exc: BaseException | None = None
            for body in payloads_ordered:
                resp = await self._client.post("/chat/completions", json=body)
                try:
                    resp.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    last_exc = exc
                    detail = getattr(exc.response, "text", "") or ""
                    if exc.response.status_code >= 400 and "response_format" in body:
                        logger.info(
                            "polza_json_mode_fallback",
                            extra={"status_code": exc.response.status_code, "detail": detail[:200]},
                        )
                        continue
                    raise exc
                return _extract_chat_text(resp.json())
            raise RuntimeError(f"polza composite failed after payloads: {last_exc!r}") from last_exc

        return await retry_async(call, attempts=self.max_retries, op_name="polza.composite")

    # ---------------- helpers ----------------

    async def _chat(self, prompt: str, op_name: str) -> str:
        assert self._client is not None or self.mock
        if self._client is None:
            await self.start()
        assert self._client is not None
        payload = {
            "model": self.text_model,
            "messages": [{"role": "user", "content": prompt}],
        }

        async def call() -> str:
            resp = await self._client.post("/chat/completions", json=payload)
            resp.raise_for_status()
            return _extract_chat_text(resp.json())

        return await retry_async(call, attempts=self.max_retries, op_name=op_name)


def _extract_chat_text(payload: dict) -> str:
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                parts.append(part.get("text") or "")
        return "".join(parts).strip()
    return ""
