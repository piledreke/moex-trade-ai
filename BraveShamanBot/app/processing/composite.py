"""Single composite LLM pass: финансовый классификатор, тикеры, summary, sentiment, сигналы.

Возвращаем только JSON без преамбулы для парсинга в pydantic-схему.
Медиа (STT / vision) остаются отдельными вызовами — здесь уже объединённый текст.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.storage.models import PostSignalInput, TickerMention


COMPOSITE_PROMPT_VERSION = "1"

COMPOSITE_SYSTEM_PROMPT = """Ты анализируешь пост из Telegram финансового канала про российский рынок MOEX.

Верни **только один валидный JSON-объект** без текста до или после и без маркированного блока Markdown.
Строго придерживайся схемы полей (не добавляй лишних ключей на верхнем уровне).

Схема:
{
  "is_financial": true/false,
  "tickers": ["SBER"], 
  "sentiment_score": число от -1.0 до 1.0,
  "importance_score": число от 0.0 до 1.0,
  "summary": "краткая summary для торгового агента на русском по правилам ниже",
  "manipulation_risk": число от 0.0 до 1.0,
  "post_type": один из trade_idea|news|opinion|education|spam|other,
  "signals": [
    {
      "ticker": "GAZP",
      "action": "LONG"|"SHORT"|"HOLD"|"NONE",
      "entry_low": число|null,
      "entry_high": число|null,
      "target": число|null,
      "stop_loss": число|null,
      "timeframe": строка|null,
      "confidence": число 0..1|null,
      "excerpt": краткая цитата-обоснование|null
    }
  ]
}

Правила для summary:
- Используй только данные поста и контекста. Не выдумывай факты.
- Тикеры в summary должны быть из списка tickers или из универсума ниже — не добавляй чужих.
- Если прогноз — пометь как мнение блогера.
- Укажи риски манipulation / рекламы если они есть и отразись в manipulation_risk.

signals:
- Если нет торговой идеи — один объект с ticker из основного упомянутого актива или "MOEX"/первый тикер, action "NONE".
- Не давай несколько конфликтующих действий для одного тикера.
- Поля ticker — только символ MOEX верхним регистром из разрешённого списка.
"""


def mock_composite_json() -> str:
    """Детеминированный ответ для тестов и ``ENABLE_POLZA_MOCK``."""

    return json.dumps(
        {
            "is_financial": True,
            "tickers": ["SBER", "GAZP"],
            "sentiment_score": 0.35,
            "importance_score": 0.55,
            "summary": "[MOCK COMPOSITE] Блогер обсуждает Сбер и Газпром, нейтрально-позитивный тон. Мнение, не факт.",
            "manipulation_risk": 0.1,
            "post_type": "opinion",
            "signals": [
                {
                    "ticker": "SBER",
                    "action": "LONG",
                    "entry_low": 280.0,
                    "entry_high": 282.5,
                    "target": 295.0,
                    "stop_loss": 274.0,
                    "timeframe": "intraday",
                    "confidence": 0.62,
                    "excerpt": "Рассмотрение лонга в коридоре.",
                },
                {"ticker": "GAZP", "action": "HOLD", "confidence": 0.4, "excerpt": "Ждём новости."},
            ],
        },
        ensure_ascii=False,
    )


class CompositeRawSignal(BaseModel):
    ticker: str = ""
    action: str = "NONE"
    entry_low: float | None = None
    entry_high: float | None = None
    target: float | None = Field(default=None)
    stop_loss: float | None = None
    timeframe: str | None = None
    confidence: float | None = None
    excerpt: str | None = None

    @field_validator("ticker")
    @classmethod
    def _upper_t(cls, value: str) -> str:
        return (value or "").strip().upper()

    def normalize_action(self) -> str:
        a = (self.action or "NONE").strip().upper()
        if a in {"LONG", "SHORT", "HOLD", "NONE"}:
            return a
        if a in {"BUY", "L"}:
            return "LONG"
        if a in {"SELL", "S"}:
            return "SHORT"
        return "NONE"


class CompositePostAnalysis(BaseModel):
    is_financial: bool = False
    tickers: list[str] = Field(default_factory=list)
    sentiment_score: float | None = None
    importance_score: float | None = None
    summary: str = ""
    manipulation_risk: float | None = None
    post_type: str | None = None
    signals: list[CompositeRawSignal] = Field(default_factory=list)

    @field_validator("tickers", mode="before")
    @classmethod
    def _upper_syms(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            return []
        return [str(t).strip().upper() for t in value if str(t).strip()]

    @field_validator("sentiment_score")
    @classmethod
    def _sentiment_clip(cls, value: Any) -> float | None:
        if value is None:
            return None
        try:
            num = float(value)
        except (TypeError, ValueError):
            return None
        return max(-1.0, min(1.0, num))

    @field_validator("importance_score", "manipulation_risk")
    @classmethod
    def _zero_one_clip(cls, value: Any) -> float | None:
        if value is None:
            return None
        try:
            num = float(value)
        except (TypeError, ValueError):
            return None
        return max(0.0, min(1.0, num))


def build_composite_user_prompt(
    channel_name: str,
    posted_at: datetime,
    raw_text: str | None,
    transcribed_audio_text: str | None,
    vision_analysis_text: str | None,
    universe: frozenset[str] | set[str],
) -> str:
    uni = sorted(universe)

    sections = []
    if raw_text and raw_text.strip():
        sections.append(f"Текст поста:\n{raw_text.strip()}")
    if transcribed_audio_text and transcribed_audio_text.strip():
        sections.append(f"Транскрипт аудио:\n{transcribed_audio_text.strip()}")
    if vision_analysis_text and vision_analysis_text.strip():
        sections.append(f"Анализ изображения/графика:\n{vision_analysis_text.strip()}")

    blob = "\n\n".join(sections) if sections else "(пустое содержимое)"
    ts = posted_at.isoformat()
    lines = (
        f"Канал: {channel_name}\n"
        f"Время UTC: {ts}\n\n"
        f"{blob}\n\n"
        f'Разрешённые тикеры MOEX для поля "tickers" и поля signal.ticker: {", ".join(uni)}.\n'
        "Если в посте упомянут актив вне этого списка — не включай его как тикер. "
        "Используй \"post_type\":\"spam\", is_financial=false если это чистый мусор/реклама не про рынок."
    )
    return lines.strip()


def _extract_json_blob(raw: str) -> dict[str, Any]:
    txt = raw.strip().strip("`")
    if txt.startswith("{") and txt.endswith("}"):
        return json.loads(txt)
    fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", raw, re.IGNORECASE | re.DOTALL)
    if fenced:
        return json.loads(fenced.group(1))
    brace = raw.find("{")
    if brace >= 0:
        depth = 0
        for i in range(brace, len(raw)):
            if raw[i] == "{":
                depth += 1
            elif raw[i] == "}":
                depth -= 1
                if depth == 0:
                    blob = raw[brace : i + 1]
                    return json.loads(blob)
                    break
        raise ValueError("unbalanced braces in LLM composite output")
    raise ValueError(f"no json object found in composite output ({raw[:160]})")


def _expand_entry_inplace(data: dict[str, Any]) -> None:
    """Allow ``entry: [low, high]`` in raw JSON before pydantic parses nested signals."""

    sigs = data.get("signals")
    if not isinstance(sigs, list):
        return
    for sig in sigs:
        if not isinstance(sig, dict):
            continue
        ent = sig.get("entry")
        if isinstance(ent, list) and len(ent) >= 2 and "entry_low" not in sig and "entry_high" not in sig:
            sig["entry_low"] = ent[0]
            sig["entry_high"] = ent[1]


def parse_composite_llm_json(raw: str) -> CompositePostAnalysis:
    data = _extract_json_blob(raw)
    if not isinstance(data, dict):
        raise ValueError("composite payload is not a JSON object")

    data.setdefault("signals", [])
    _expand_entry_inplace(data)
    normalized = CompositePostAnalysis.model_validate(data)

    clipped = normalized.model_copy(
        update={
            "tickers": [t.upper() for t in normalized.tickers],
        }
    )
    return clipped


def filter_to_universe(symbols: list[str], universe: set[str]) -> list[str]:
    return [t.upper() for t in symbols if t.upper() in universe]


_ACTION_RANK: dict[str, int] = {"LONG": 4, "SHORT": 4, "HOLD": 2, "NONE": 1}


def _signal_rank(action: str) -> int:
    return _ACTION_RANK.get(action, 0)


def dedupe_post_signals(signals: list[PostSignalInput]) -> list[PostSignalInput]:
    """One row per ticker per post: prefer LONG/SHORT, then higher confidence."""

    by_ticker: dict[str, PostSignalInput] = {}
    for sig in signals:
        sym = sig.ticker.strip().upper()
        if not sym:
            continue
        prev = by_ticker.get(sym)
        if prev is None:
            by_ticker[sym] = sig
            continue
        if _signal_rank(sig.action) > _signal_rank(prev.action):
            by_ticker[sym] = sig
        elif _signal_rank(sig.action) == _signal_rank(prev.action):
            if (sig.confidence or 0.0) >= (prev.confidence or 0.0):
                by_ticker[sym] = sig
    return sorted(by_ticker.values(), key=lambda item: item.ticker)


def analysis_to_signals(
    analysis: CompositePostAnalysis,
    universe: set[str],
    default_manipulation: float | None = None,
) -> list[PostSignalInput]:
    out: list[PostSignalInput] = []
    m_risk_default = analysis.manipulation_risk
    if m_risk_default is None:
        m_risk_default = default_manipulation

    for raw in analysis.signals:
        sym = raw.ticker.upper() if raw.ticker else ""
        if not sym or sym not in universe:
            continue
        action = raw.normalize_action()
        elo, ehi = raw.entry_low, raw.entry_high

        excerpt = raw.excerpt
        if excerpt and len(excerpt) > 480:
            excerpt = excerpt[:477] + "…"

        out.append(
            PostSignalInput(
                ticker=sym,
                action=action,  # type: ignore[arg-type]
                entry_low=float(elo) if elo is not None else None,
                entry_high=float(ehi) if ehi is not None else None,
                target_price=float(raw.target) if raw.target is not None else None,
                stop_loss=float(raw.stop_loss) if raw.stop_loss is not None else None,
                timeframe=(raw.timeframe.strip()[:32] if raw.timeframe else None),
                confidence=raw.confidence if raw.confidence is not None else None,
                manipulation_risk=m_risk_default,
                post_type=(analysis.post_type or "").strip()[:48] if analysis.post_type else None,
                excerpt=excerpt,
            )
        )
    return dedupe_post_signals(out)


def merge_ticker_mentions(
    local_mentions: list[TickerMention],
    llm_symbols: list[str],
    universe: set[str],
) -> list[TickerMention]:
    """Union local-regex/dictionary mentions with composite LLM ticker list."""

    by_sym: dict[str, TickerMention] = {m.symbol.upper(): m for m in local_mentions}
    for sym in filter_to_universe(list(dict.fromkeys(llm_symbols)), universe):
        if sym not in by_sym:
            by_sym[sym] = TickerMention(symbol=sym, confidence=0.82, mention_source="composite")
    return sorted(by_sym.values(), key=lambda item: (-item.confidence, item.symbol))
