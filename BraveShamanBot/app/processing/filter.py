"""Filter out spammy / non-financial Telegram posts.

Hybrid strategy:
1. Cheap heuristic based on dictionaries.
2. Optional LLM tie-breaker when the heuristic is ambivalent.

The heuristic alone is enough for the obvious-spam and obvious-finance cases;
the LLM only sees the in-between ones.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Awaitable, Callable

from app.config import settings
from app.processing.ticker_extractor import TickerExtractor

logger = logging.getLogger(__name__)


FINANCIAL_KEYWORDS = (
    "акция", "акции", "биржа", "мосбиржа", "moex",
    "купить", "продать", "лонг", "шорт",
    "дивиденды", "отчет", "отчёт", "прибыль", "выручка",
    "цель", "таргет", "уровень", "поддержка", "сопротивление",
    "пробой", "тренд", "свеча", "график",
    "фьючерс", "индекс", "imoex",
    "объем", "объём", "ликвидность",
    "гэп", "коррекция", "рост", "падение",
    "ipo", "buyback", "санкции", "дивы",
)

SPAM_KEYWORDS = (
    "розыгрыш", "казино", "ставки", "подписывайся",
    "промокод", "скидка", "курс по заработку",
    "вакансия", "реклама", "партнерский",
    "партнёрский", "easycoin", "1xbet", "1хбет",
)


_FIN_RE = re.compile(r"|".join(re.escape(k) for k in FINANCIAL_KEYWORDS), re.IGNORECASE)
_SPAM_RE = re.compile(r"|".join(re.escape(k) for k in SPAM_KEYWORDS), re.IGNORECASE)


@dataclass
class FilterDecision:
    is_financial: bool
    reason: str
    used_llm: bool = False


LlmClassifier = Callable[[str], Awaitable[bool]]


class FinancialPostFilter:
    def __init__(
        self,
        ticker_extractor: TickerExtractor,
        llm_classifier: LlmClassifier | None = None,
        mode: str | None = None,
    ) -> None:
        self.ticker_extractor = ticker_extractor
        self.llm_classifier = llm_classifier
        self.mode = (mode or settings.financial_filter_mode).lower()

    def heuristic(self, text: str | None, has_media: bool) -> FilterDecision:
        cleaned = (text or "").strip()
        if not cleaned:
            if has_media:
                # Image-only posts can still be relevant (it's a chart).
                return FilterDecision(is_financial=True, reason="media_only_keep")
            return FilterDecision(is_financial=False, reason="empty")

        fin_hits = bool(_FIN_RE.search(cleaned))
        spam_hits = bool(_SPAM_RE.search(cleaned))
        tickers = self.ticker_extractor.extract_local(cleaned).symbols

        # Strong positives.
        if tickers:
            if spam_hits and not fin_hits and len(cleaned) < 60:
                return FilterDecision(is_financial=False, reason="ticker_in_spammy_short")
            return FilterDecision(is_financial=True, reason="tickers_present")
        if fin_hits and not spam_hits:
            return FilterDecision(is_financial=True, reason="financial_keywords")

        # Strong negatives.
        if spam_hits and not fin_hits:
            return FilterDecision(is_financial=False, reason="spam_only")
        if len(cleaned) < 40 and not fin_hits and not has_media:
            return FilterDecision(is_financial=False, reason="too_short")

        # Ambiguous: financial AND spam, or no signal at all.
        if fin_hits and spam_hits:
            return FilterDecision(is_financial=True, reason="financial_and_spam_keep")
        return FilterDecision(is_financial=False, reason="no_signal")

    async def is_financial_post(
        self,
        text: str | None,
        channel_name: str | None = None,
        has_media: bool = False,
    ) -> FilterDecision:
        decision = self.heuristic(text, has_media=has_media)

        if self.mode == "heuristic" or self.llm_classifier is None:
            return decision

        # `hybrid`: only call the LLM when the heuristic is shaky.
        ambiguous_reasons = {"no_signal", "financial_and_spam_keep", "media_only_keep"}
        if self.mode == "hybrid" and decision.reason not in ambiguous_reasons:
            return decision

        if not text:
            return decision

        try:
            llm_decision = await self.llm_classifier(text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("filter_llm_failed", extra={"error": str(exc)})
            return decision

        return FilterDecision(
            is_financial=bool(llm_decision),
            reason=f"{decision.reason}+llm",
            used_llm=True,
        )
