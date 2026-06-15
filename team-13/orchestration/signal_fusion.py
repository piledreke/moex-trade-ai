"""Merge news + tech signals into priority scores."""

from __future__ import annotations

POSITIVE_SIGNALS = {"POSITIVE", "STRONG_POSITIVE"}
NEGATIVE_SIGNALS = {"NEGATIVE", "STRONG_NEGATIVE"}


def is_positive_news(signal: dict) -> bool:
    return (signal.get("signal") or "").upper() in POSITIVE_SIGNALS


def is_negative_news(signal: dict) -> bool:
    return (signal.get("signal") or "").upper() in NEGATIVE_SIGNALS


def composite_score(news: dict, tech: dict) -> float:
    """Universe scan ranking: tech + news + sentiment + freshness."""
    from orchestration.staleness import freshness_score, tech_score_normalized

    tech_n = tech_score_normalized(tech)
    news_conf = float(news.get("confidence", 0) or 0)
    sentiment = abs(float(news.get("weighted_sentiment", 0) or 0))
    fresh = freshness_score(news) if news else 0.0
    return (
        0.40 * tech_n
        + 0.30 * news_conf
        + 0.20 * sentiment
        + 0.10 * fresh
    ) * 100.0


def deterministic_priority(
    news: dict, tech: dict, freshness: float = 1.0
) -> float:
    news_conf = float(news.get("confidence", 0) or 0)
    sentiment = abs(float(news.get("weighted_sentiment", 0) or 0))
    tech_score = float(tech.get("technical_score", 0) or 0) / 100.0
    tech_conf = float(tech.get("confidence", 0) or 0)
    return (
        news_conf * 0.35
        + sentiment * 0.25
        + tech_score * 0.30
        + tech_conf * 0.05
        + freshness * 0.05
    )
