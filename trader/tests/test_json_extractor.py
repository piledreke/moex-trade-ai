import pytest

from prompt_framework.json_extract import JSONExtractError, extract_json_object


def test_plain_json() -> None:
    data = extract_json_object('{"decisions": [], "portfolio_comment": ""}')
    assert data["decisions"] == []


def test_fenced_json() -> None:
    raw = 'Here:\n```json\n{"decisions": [{"ticker": "SBER"}]}\n```'
    data = extract_json_object(raw)
    assert data["decisions"][0]["ticker"] == "SBER"


def test_empty_raises() -> None:
    with pytest.raises(JSONExtractError):
        extract_json_object("   ")
