"""Staleness checks for news, tech, and market data."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import config


def _parse_ts(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    text = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def news_latest_ts(signal: dict) -> Optional[datetime]:
    latest = _parse_ts(signal.get("latest_post_at"))
    if latest:
        return latest
    for item in signal.get("top_items") or []:
        ts = _parse_ts(item.get("timestamp"))
        if ts and (latest is None or ts > latest):
            latest = ts
    return latest


def is_news_stale(signal: dict) -> bool:
    if not signal or signal.get("source") == "neutral_fallback":
        return False
    latest = news_latest_ts(signal)
    if not latest:
        return True
    age = (datetime.now(timezone.utc) - latest).total_seconds()
    return age > config.NEWS_MAX_STALENESS_SECONDS


def is_tech_stale(rec: dict) -> bool:
    if not rec:
        return True
    for key in ("updated_at", "ts", "timestamp", "created_at"):
        ts = _parse_ts(rec.get(key))
        if ts:
            age = (datetime.now(timezone.utc) - ts).total_seconds()
            return age > config.TECH_MAX_STALENESS_SECONDS
    return False


def freshness_score(signal: dict) -> float:
    latest = news_latest_ts(signal)
    if not latest:
        return 0.0
    age = (datetime.now(timezone.utc) - latest).total_seconds()
    if age <= 0:
        return 1.0
    half_life = max(60.0, config.NEWS_MAX_STALENESS_SECONDS / 2)
    return max(0.0, min(1.0, 1.0 - age / (half_life * 2)))


def tech_score_normalized(rec: dict) -> float:
    score = rec.get("technical_score") or rec.get("score") or 0
    try:
        val = float(score)
    except (TypeError, ValueError):
        return 0.0
    if val > 1.0:
        return min(1.0, val / 100.0)
    return max(0.0, min(1.0, val))
