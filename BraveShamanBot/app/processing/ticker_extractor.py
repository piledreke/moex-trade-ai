"""Extract MOEX tickers from free-form Russian text.

Order of precedence:
1) Explicit tickers (``$SBER``, ``#SBER``, raw ``SBER``).
2) Russian-language aliases / slang (``сбер`` -> ``SBER``).
3) Optional LLM fallback (only if 1 and 2 produced nothing).

The LLM is never allowed to invent tickers outside `UNIVERSE`.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from app.storage.models import TickerMention

logger = logging.getLogger(__name__)


TICKERS: dict[str, str] = {
    "SBER": "Сбербанк",
    "GAZP": "Газпром",
    "LKOH": "Лукойл",
    "ROSN": "Роснефть",
    "VTBR": "ВТБ",
    "YDEX": "Яндекс",
    "PLZL": "Полюс",
    "T": "Т-Технологии",
    "NVTK": "Новатэк",
    "X5": "X5 Group",
    "GMKN": "Норникель",
    "MGNT": "Магнит",
    "ALRS": "Алроса",
    "AFLT": "Аэрофлот",
    "CHMF": "Северсталь",
    "NLMK": "НЛМК",
    "MOEX": "Московская биржа",
    "SNGSP": "Сургутнефтегаз преф",
    "MTSS": "МТС",
    "PIKK": "ПИК",
}


TICKER_ALIASES: dict[str, str] = {
    "сбер": "SBER",
    "сбербанк": "SBER",
    "зелёный": "SBER",
    "зеленый": "SBER",
    "газпром": "GAZP",
    "газ": "GAZP",
    "газик": "GAZP",
    "лукойл": "LKOH",
    "лукошко": "LKOH",
    "лук": "LKOH",
    "роснефть": "ROSN",
    "росня": "ROSN",
    "втб": "VTBR",
    "яндекс": "YDEX",
    "янд": "YDEX",
    "полюс": "PLZL",
    "золото": "PLZL",
    "тинькофф": "T",
    "т-банк": "T",
    "тбанк": "T",
    "т технологии": "T",
    "новатэк": "NVTK",
    "новатек": "NVTK",
    "x5": "X5",
    "пятерочка": "X5",
    "пятёрочка": "X5",
    "норникель": "GMKN",
    "гмк": "GMKN",
    "магнит": "MGNT",
    "алроса": "ALRS",
    "алмазы": "ALRS",
    "аэрофлот": "AFLT",
    "аэра": "AFLT",
    "северсталь": "CHMF",
    "север": "CHMF",
    "нлмк": "NLMK",
    "мосбиржа": "MOEX",
    "биржа": "MOEX",
    "сургут преф": "SNGSP",
    "сургут ап": "SNGSP",
    "мтс": "MTSS",
    "пик": "PIKK",
    "пикк": "PIKK",
}


_EXPLICIT_TICKER_RE = re.compile(r"(?<![A-Za-z0-9])[\$#]?([A-Z][A-Z0-9]{0,5})(?![A-Za-z0-9])")


@dataclass
class TickerExtractionResult:
    mentions: list[TickerMention]

    @property
    def symbols(self) -> list[str]:
        return [m.symbol for m in self.mentions]


class TickerExtractor:
    """Pure-Python ticker extractor with an optional async LLM fallback."""

    def __init__(
        self,
        universe: Iterable[str],
        aliases: dict[str, str] | None = None,
        explicit_ticker_set: set[str] | None = None,
    ) -> None:
        self.universe = {s.upper() for s in universe}
        self.aliases = dict(aliases or TICKER_ALIASES)
        # Sort aliases by length desc so multi-word aliases match before substrings.
        self._sorted_alias_keys: list[str] = sorted(self.aliases.keys(), key=len, reverse=True)
        self.explicit_ticker_set = explicit_ticker_set or set(self.universe)

    def extract_local(self, text: str | None) -> TickerExtractionResult:
        if not text:
            return TickerExtractionResult(mentions=[])

        found: dict[str, TickerMention] = {}

        # 1) Explicit tokens.
        for match in _EXPLICIT_TICKER_RE.finditer(text):
            symbol = match.group(1).upper()
            if symbol in self.explicit_ticker_set and symbol in self.universe:
                found.setdefault(
                    symbol,
                    TickerMention(symbol=symbol, confidence=1.0, mention_source="regex"),
                )

        # 2) Russian aliases.
        lowered = text.lower()
        for alias in self._sorted_alias_keys:
            if alias in lowered:
                # Word-boundary-ish check: avoid matching "сбербанковский" via "сбер".
                if not _alias_matches_word(lowered, alias):
                    continue
                symbol = self.aliases[alias].upper()
                if symbol not in self.universe:
                    continue
                # Don't override a higher-confidence regex hit.
                existing = found.get(symbol)
                if existing is None:
                    found[symbol] = TickerMention(
                        symbol=symbol, confidence=0.85, mention_source="dictionary"
                    )

        return TickerExtractionResult(mentions=list(found.values()))

    async def extract(
        self,
        text: str | None,
        llm_fallback=None,
    ) -> TickerExtractionResult:
        """Run local extraction; optionally fall back to LLM if nothing was found.

        ``llm_fallback`` must be a coroutine ``llm_fallback(text, universe) -> Sequence[str]``.
        Returned LLM symbols are intersected with ``universe`` before use.
        """

        local = self.extract_local(text)
        if local.mentions or llm_fallback is None or not text:
            return local
        try:
            raw_symbols: Sequence[str] = await llm_fallback(text, sorted(self.universe))
        except Exception as exc:  # noqa: BLE001
            logger.warning("ticker_llm_fallback_failed", extra={"error": str(exc)})
            return local
        out: dict[str, TickerMention] = {}
        for symbol in raw_symbols:
            normalized = (symbol or "").strip().upper()
            if not normalized or normalized not in self.universe:
                continue
            out.setdefault(
                normalized,
                TickerMention(symbol=normalized, confidence=0.6, mention_source="llm"),
            )
        return TickerExtractionResult(mentions=list(out.values()) or local.mentions)


def _alias_matches_word(haystack: str, alias: str) -> bool:
    """Check that an alias appears as a whole token, not glued to a longer word."""

    idx = 0
    while True:
        pos = haystack.find(alias, idx)
        if pos < 0:
            return False
        before = haystack[pos - 1] if pos > 0 else " "
        after_index = pos + len(alias)
        after = haystack[after_index] if after_index < len(haystack) else " "
        # Allow Cyrillic + Latin letters and digits as boundary blockers.
        if not _is_word_char(before) and not _is_word_char(after):
            return True
        idx = pos + 1


def _is_word_char(ch: str) -> bool:
    if not ch:
        return False
    if ch.isalnum():
        return True
    if "а" <= ch <= "я" or "А" <= ch <= "Я":
        return True
    if ch in ("ё", "Ё"):
        return True
    return False
