from __future__ import annotations

import json

import pytest

from app.processing.composite import (
    analysis_to_signals,
    dedupe_post_signals,
    mock_composite_json,
    parse_composite_llm_json,
)
from app.storage.models import PostSignalInput


UNIVERSE = {"SBER", "GAZP", "LKOH"}


def test_parse_composite_plain_json() -> None:
    analysis = parse_composite_llm_json(mock_composite_json())
    assert analysis.is_financial is True
    assert "SBER" in analysis.tickers
    assert len(analysis.signals) >= 2


def test_parse_composite_markdown_fence() -> None:
    payload = json.loads(mock_composite_json())
    wrapped = "```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"
    analysis = parse_composite_llm_json(wrapped)
    assert analysis.summary


def test_parse_composite_entry_array_expanded() -> None:
    raw = json.dumps(
        {
            "is_financial": True,
            "tickers": ["LKOH"],
            "summary": "test",
            "signals": [{"ticker": "LKOH", "action": "LONG", "entry": [100.0, 101.5]}],
        }
    )
    analysis = parse_composite_llm_json(raw)
    assert analysis.signals[0].entry_low == 100.0
    assert analysis.signals[0].entry_high == 101.5


def test_analysis_to_signals_keeps_none_and_filters_universe() -> None:
    raw = json.dumps(
        {
            "is_financial": True,
            "tickers": ["SBER", "AAPL"],
            "summary": "x",
            "signals": [
                {"ticker": "SBER", "action": "NONE", "excerpt": "no trade"},
                {"ticker": "AAPL", "action": "LONG"},
            ],
        }
    )
    analysis = parse_composite_llm_json(raw)
    out = analysis_to_signals(analysis, UNIVERSE)
    assert len(out) == 1
    assert out[0].ticker == "SBER"
    assert out[0].action == "NONE"


def test_dedupe_post_signals_prefers_long_over_hold() -> None:
    dupes = [
        PostSignalInput(ticker="SBER", action="HOLD", confidence=0.9),
        PostSignalInput(ticker="SBER", action="LONG", confidence=0.5),
    ]
    out = dedupe_post_signals(dupes)
    assert len(out) == 1
    assert out[0].action == "LONG"


def test_dedupe_post_signals_higher_confidence_same_action() -> None:
    dupes = [
        PostSignalInput(ticker="GAZP", action="SHORT", confidence=0.3),
        PostSignalInput(ticker="GAZP", action="SHORT", confidence=0.8),
    ]
    out = dedupe_post_signals(dupes)
    assert out[0].confidence == 0.8


def test_parse_invalid_json_raises() -> None:
    with pytest.raises((ValueError, json.JSONDecodeError)):
        parse_composite_llm_json("not json at all")
