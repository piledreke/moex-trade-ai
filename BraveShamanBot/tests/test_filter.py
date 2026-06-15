from __future__ import annotations

import pytest

from app.processing.filter import FinancialPostFilter
from app.processing.ticker_extractor import TICKER_ALIASES, TickerExtractor

UNIVERSE = {"SBER", "GAZP", "LKOH", "ROSN", "VTBR", "T"}


@pytest.fixture
def filt() -> FinancialPostFilter:
    extractor = TickerExtractor(universe=UNIVERSE, aliases=TICKER_ALIASES)
    return FinancialPostFilter(extractor, llm_classifier=None, mode="heuristic")


@pytest.mark.asyncio
async def test_spam_rejected(filt: FinancialPostFilter) -> None:
    text = "Розыгрыш айфона! Подписывайся и получай промокод"
    decision = await filt.is_financial_post(text)
    assert decision.is_financial is False


@pytest.mark.asyncio
async def test_financial_keywords_pass(filt: FinancialPostFilter) -> None:
    text = "Индекс мосбиржи в коррекции, пробой уровня поддержки 3000."
    decision = await filt.is_financial_post(text)
    assert decision.is_financial is True


@pytest.mark.asyncio
async def test_ticker_pass(filt: FinancialPostFilter) -> None:
    text = "Сегодня Сбер обновил максимум"
    decision = await filt.is_financial_post(text)
    assert decision.is_financial is True


@pytest.mark.asyncio
async def test_short_chatter_rejected(filt: FinancialPostFilter) -> None:
    decision = await filt.is_financial_post("привет")
    assert decision.is_financial is False


@pytest.mark.asyncio
async def test_empty_text_with_media_kept(filt: FinancialPostFilter) -> None:
    decision = await filt.is_financial_post("", has_media=True)
    assert decision.is_financial is True


@pytest.mark.asyncio
async def test_hybrid_uses_llm_on_ambiguous() -> None:
    extractor = TickerExtractor(universe=UNIVERSE, aliases=TICKER_ALIASES)
    called: list[str] = []

    async def llm(text: str) -> bool:
        called.append(text)
        return True

    hybrid = FinancialPostFilter(extractor, llm_classifier=llm, mode="hybrid")
    # No ticker, no financial keywords, no spam — should hit the LLM.
    decision = await hybrid.is_financial_post("Сегодня хорошая погода и настроение тоже хорошее")
    assert decision.used_llm is True
    assert decision.is_financial is True
    assert called
