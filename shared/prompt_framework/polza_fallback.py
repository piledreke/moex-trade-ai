"""Parse comma-separated Polza/Ollama model fallback lists."""

from __future__ import annotations


def parse_model_list(raw: str) -> list[str]:
    if not raw or not str(raw).strip():
        return []
    return [m.strip() for m in str(raw).split(",") if m.strip()]
