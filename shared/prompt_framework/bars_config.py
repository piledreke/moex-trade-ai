"""Bar-count helpers for multi-timeframe prompts."""

from __future__ import annotations

from typing import Any


def parse_bars_by_timeframe(raw: str) -> dict[str, int]:
    out: dict[str, int] = {}
    if not raw or not str(raw).strip():
        return out
    for part in str(raw).split(","):
        part = part.strip()
        if not part or ":" not in part:
            continue
        tf, count = part.split(":", 1)
        try:
            out[tf.strip()] = int(count.strip())
        except ValueError:
            continue
    return out


def bars_for_interval(interval: str, bars_map: dict[str, Any] | None, default: int = 12) -> int:
    if not bars_map:
        return default
    if interval in bars_map:
        try:
            return int(bars_map[interval])
        except (TypeError, ValueError):
            pass
    for key, val in bars_map.items():
        if str(key).replace("m", "") == str(interval).replace("m", ""):
            try:
                return int(val)
            except (TypeError, ValueError):
                break
    return default
