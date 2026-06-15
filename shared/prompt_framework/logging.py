"""LLM call audit record (no secrets)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


@dataclass
class LLMCallRecord:
    component: str
    prompt_id: str
    prompt_version: str
    model: str = ""
    input_hash: str = ""
    request_json: str = ""
    response_text: str = ""
    parsed_json: str = ""
    validation_status: str = "pending"
    validation_error: str = ""
    usage_json: str = ""
    ts: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def truncated(self, max_chars: int = 8192) -> "LLMCallRecord":
        def clip(s: str) -> str:
            if len(s) <= max_chars:
                return s
            return s[:max_chars] + "…[truncated]"

        self.request_json = clip(self.request_json)
        self.response_text = clip(self.response_text)
        self.parsed_json = clip(self.parsed_json)
        return self


def hash_payload(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
