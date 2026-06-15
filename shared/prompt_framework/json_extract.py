"""Extract first JSON object from LLM text."""

from __future__ import annotations

import json
import re
from typing import Any


class JSONExtractError(ValueError):
    pass


def extract_json_object(text: str) -> dict[str, Any]:
    if not text or not str(text).strip():
        raise JSONExtractError("empty response")

    raw = str(text).strip()

    # Plain JSON
    if raw.startswith("{") and raw.endswith("}"):
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

    # Markdown fence
    fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", raw, re.IGNORECASE | re.DOTALL)
    if fenced:
        try:
            data = json.loads(fenced.group(1))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

    # First balanced brace object
    start = raw.find("{")
    if start >= 0:
        depth = 0
        for i in range(start, len(raw)):
            ch = raw[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        data = json.loads(raw[start : i + 1])
                        if isinstance(data, dict):
                            return data
                    except json.JSONDecodeError:
                        break

    # Reasoning models: trailing JSON after prose
    for match in re.finditer(r"\{[\s\S]*\}", raw):
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue

    raise JSONExtractError("no valid JSON object found")
