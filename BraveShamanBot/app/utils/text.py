"""String cleanup helpers used by the summarizer / heuristics."""
from __future__ import annotations

import re


_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF]",
    flags=re.UNICODE,
)

_URL_RE = re.compile(r"https?://\S+|t\.me/\S+", flags=re.IGNORECASE)
_WS_RE = re.compile(r"\s+")
_MENTION_RE = re.compile(r"(?<!\w)@\w+")


def strip_emojis(text: str) -> str:
    return _EMOJI_RE.sub("", text or "")


def strip_links(text: str) -> str:
    return _URL_RE.sub("", text or "")


def strip_mentions(text: str) -> str:
    return _MENTION_RE.sub("", text or "")


def normalize_whitespace(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").replace("\u00a0", " ")).strip()


def shorten(text: str, limit: int) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"
