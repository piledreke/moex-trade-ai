from __future__ import annotations

import pytest

from app.processing.ticker_extractor import TICKER_ALIASES, TickerExtractor

UNIVERSE = {
    "SBER", "GAZP", "LKOH", "ROSN", "VTBR", "YDEX", "PLZL", "T",
    "NVTK", "X5", "GMKN", "MGNT", "ALRS", "AFLT", "CHMF", "NLMK",
    "MOEX", "SNGSP", "MTSS", "PIKK",
}


@pytest.fixture
def extractor() -> TickerExtractor:
    return TickerExtractor(universe=UNIVERSE, aliases=TICKER_ALIASES)


def test_alias_sber(extractor: TickerExtractor) -> None:
    res = extractor.extract_local("Сегодня Сбер на максимумах")
    assert "SBER" in res.symbols


def test_alias_lukoshko(extractor: TickerExtractor) -> None:
    res = extractor.extract_local("Подкупаю Лукошко, ждём дивы")
    assert "LKOH" in res.symbols


def test_alias_tinkoff(extractor: TickerExtractor) -> None:
    res = extractor.extract_local("Беру Тинькофф, отчётность сильная")
    assert "T" in res.symbols


def test_explicit_ticker(extractor: TickerExtractor) -> None:
    res = extractor.extract_local("$SBER пробил уровень 320, идём в лонг")
    assert "SBER" in res.symbols


def test_unknown_ticker_not_picked(extractor: TickerExtractor) -> None:
    res = extractor.extract_local("AAPL обновил максимум")
    assert "AAPL" not in res.symbols


def test_no_partial_alias_match(extractor: TickerExtractor) -> None:
    """Aliases must not match inside longer Russian words."""

    # `сбер` is an alias of SBER — but `сбербанковский` is a single longer
    # token, so we must NOT extract SBER from it.
    res = extractor.extract_local("сбербанковский кодекс")
    assert "SBER" not in res.symbols

    # `гмк` shouldn't trigger on random shorter substrings.
    res2 = extractor.extract_local("гмм гмл")
    assert "GMKN" not in res2.symbols

    # Proper word form does match.
    res3 = extractor.extract_local("Сегодня лукошко выросло на росте нефти")
    assert "LKOH" in res3.symbols


@pytest.mark.asyncio
async def test_llm_fallback_filters_universe(extractor: TickerExtractor) -> None:
    async def fake_llm(text: str, universe):  # noqa: ARG001
        return ["AAPL", "SBER", "FAKE"]

    res = await extractor.extract("неопределённый текст", llm_fallback=fake_llm)
    assert res.symbols == ["SBER"]


@pytest.mark.asyncio
async def test_llm_not_called_when_local_finds(extractor: TickerExtractor) -> None:
    calls = []

    async def fake_llm(text, universe):  # noqa: ARG001
        calls.append(text)
        return ["GAZP"]

    res = await extractor.extract("Сбер на максимумах", llm_fallback=fake_llm)
    assert "SBER" in res.symbols
    assert not calls
