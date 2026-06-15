"""MOEX equity session open/close times (MSK) from calendar + defaults."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from typing import Optional

from app.config import Settings, get_settings


@dataclass(frozen=True)
class MarketHours:
    """Market session bounds for a calendar date."""

    open_time: time
    close_time: time
    session_kind: str  # "full" | "short"

    def open_minutes(self) -> int:
        return self.open_time.hour * 60 + self.open_time.minute

    def close_minutes(self) -> int:
        return self.close_time.hour * 60 + self.close_time.minute


def _parse_hhmm(value: str) -> time:
    parts = str(value).strip().split(":")
    return time(int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)


def _parse_session_time(raw: Optional[str]) -> Optional[time]:
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if "T" in text:
        text = text.split("T", 1)[1][:8]
    if len(text) >= 5 and ":" in text:
        return _parse_hhmm(text[:5])
    return None


def _is_short_session_row(
    row: Optional[dict],
    d: date,
    short_close: time,
) -> bool:
    if d.weekday() >= 5:
        return True
    if not row:
        return False
    end_t = _parse_session_time(row.get("session_end"))
    if end_t is not None:
        return end_t <= time(short_close.hour, short_close.minute)
    return False


def market_hours_for_date(
    d: date,
    *,
    is_trading: bool,
    calendar_row: Optional[dict] = None,
    settings: Optional[Settings] = None,
) -> Optional[MarketHours]:
    """Resolve MOEX session hours for a date (None if market closed)."""
    if not is_trading:
        return None
    s = settings or get_settings()
    weekday_open = _parse_hhmm(s.market_weekday_open)
    weekday_close = _parse_hhmm(s.market_weekday_close)
    short_open = _parse_hhmm(s.market_short_open)
    short_close = _parse_hhmm(s.market_short_close)

    if _is_short_session_row(calendar_row, d, short_close):
        return MarketHours(
            open_time=short_open,
            close_time=short_close,
            session_kind="short",
        )
    return MarketHours(
        open_time=weekday_open,
        close_time=weekday_close,
        session_kind="full",
    )
