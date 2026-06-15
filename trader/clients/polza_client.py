"""Polza AI chat completions client."""

from __future__ import annotations

from typing import Optional

import requests

import config
from logger_setup import log


class PolzaClient:
    def __init__(self):
        self.base_url = config.POLZA_BASE_URL.rstrip("/")
        self.api_key = config.POLZA_API_KEY or ""
        if "localhost:11434" in self.base_url and not self.api_key:
            self.api_key = "ollama"
            log.info("Using Ollama at %s (placeholder API key)", self.base_url)

    def chat(
        self,
        messages: list[dict],
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> Optional[str]:
        if not self.api_key and "localhost:11434" not in self.base_url:
            log.error("POLZA_API_KEY is not set")
            return None
        if timeout is None:
            timeout = config.POLZA_TIMEOUT_SEC
        try:
            resp = requests.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
                json={
                    "model": model or config.TRADING_MODEL,
                    "messages": messages,
                    "temperature": temperature if temperature is not None else config.TRADING_MODEL_TEMPERATURE,
                    "max_tokens": max_tokens or config.TRADING_MODEL_MAX_TOKENS,
                },
                timeout=timeout,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]
        except Exception as e:
            log.error(f"Polza API call failed: {e}")
            return None
