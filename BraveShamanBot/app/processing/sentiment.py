"""Lexicon-based sentiment scoring with optional LLM override.

Returns a number in [-1, 1] plus an "importance" weight in [0, 1] used by the
trading agent to prioritise news.
"""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from typing import Awaitable, Callable

logger = logging.getLogger(__name__)


POSITIVE_WORDS = (
    "рост", "растет", "растёт", "вырастет", "вырос", "лонг", "buy",
    "покупаю", "купить", "бычий", "бычьи", "пробой вверх", "позитив",
    "рекорд", "дивиденды", "buyback", "выкуп", "сильный отчет", "сильный отчёт",
    "прибыль", "выручка выросла", "целевая цена повышена", "выходим в плюс",
    "иду в лонг", "потенциал роста", "оптимизм", "восстановление",
)

NEGATIVE_WORDS = (
    "падение", "падает", "обвал", "обвалился", "шорт", "sell", "медвежий",
    "медвежьи", "санкции", "негатив", "просадка", "убыток", "слабый отчет",
    "слабый отчёт", "распродажа", "коррекция", "выйти", "продаю", "продать",
    "цели снижены", "снижают прогноз", "потери", "стоп", "стоп-лосс",
    "паника", "распад", "дивиденды отменены", "отмена дивидендов",
)

URGENT_WORDS = (
    "срочно", "молния", "breaking", "санкции", "buyback", "дивиденды",
    "авария", "отчет", "отчёт", "ipo", "делистинг", "оферта", "крах",
    "обвал", "цб", "ставка", "ключевая ставка",
)


_POS_RE = re.compile(r"|".join(re.escape(w) for w in POSITIVE_WORDS), re.IGNORECASE)
_NEG_RE = re.compile(r"|".join(re.escape(w) for w in NEGATIVE_WORDS), re.IGNORECASE)
_URG_RE = re.compile(r"|".join(re.escape(w) for w in URGENT_WORDS), re.IGNORECASE)


@dataclass
class SentimentResult:
    score: float
    importance: float


LlmSentiment = Callable[[str], Awaitable[float]]


class SentimentScorer:
    def __init__(self, llm_scorer: LlmSentiment | None = None) -> None:
        self.llm_scorer = llm_scorer

    def heuristic(self, text: str | None, tickers_count: int) -> SentimentResult:
        if not text:
            return SentimentResult(score=0.0, importance=0.1)

        pos_hits = len(_POS_RE.findall(text))
        neg_hits = len(_NEG_RE.findall(text))
        urg_hits = len(_URG_RE.findall(text))

        raw = (pos_hits - neg_hits) / max(1, pos_hits + neg_hits)
        score = max(-1.0, min(1.0, raw))

        text_len = len(text)
        len_signal = min(1.0, math.log1p(text_len) / 8.0)
        urgency_signal = min(1.0, urg_hits / 3.0)
        ticker_signal = min(1.0, tickers_count / 3.0)
        importance = max(
            0.1,
            min(
                1.0,
                0.35 * len_signal + 0.35 * urgency_signal + 0.3 * ticker_signal,
            ),
        )
        return SentimentResult(score=round(score, 3), importance=round(importance, 3))

    async def score(self, text: str | None, tickers_count: int) -> SentimentResult:
        base = self.heuristic(text, tickers_count)
        if self.llm_scorer is None or not text:
            return base
        try:
            llm_score = await self.llm_scorer(text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("sentiment_llm_failed", extra={"error": str(exc)})
            return base
        if llm_score is None:
            return base
        try:
            value = float(llm_score)
        except (TypeError, ValueError):
            return base
        clipped = max(-1.0, min(1.0, value))
        return SentimentResult(score=round(clipped, 3), importance=base.importance)
