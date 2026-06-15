"""MOEX market schedule: when the agent may trade vs when trader cycles run."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional, Tuple

import config

MSK = timezone(timedelta(hours=3))

_calendar_service = None


@dataclass(frozen=True)
class SessionStatus:
    """Resolved schedule state for a moment in MSK."""

    trade_date: date
    is_trading_day: bool
    market_open: Optional[time]
    market_close: Optional[time]
    session_kind: str  # full | short | closed
    agent_trade_start: Optional[time]
    agent_trade_end: Optional[time]
    operational_start: Optional[time]
    operational_end: Optional[time]

    @property
    def closed(self) -> bool:
        return not self.is_trading_day or self.market_open is None


def _parse_hhmm(value: str) -> time:
    parts = str(value).strip().split(":")
    return time(int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)


def _minutes_since_midnight(t: time) -> int:
    return t.hour * 60 + t.minute


def _subtract_minutes(t: time, minutes: int) -> time:
    total = max(0, _minutes_since_midnight(t) - minutes)
    return time(total // 60, total % 60)


def _now_msk(now: Optional[datetime] = None) -> datetime:
    now = now or datetime.now(MSK)
    if now.tzinfo is None:
        return now.replace(tzinfo=MSK)
    return now.astimezone(MSK)


def _tech_db_path() -> str:
    explicit = os.environ.get("MOEX_DB_PATH") or os.environ.get("DB_PATH")
    if explicit and "tech_agent" in explicit:
        return explicit
    if explicit and os.path.isfile(explicit):
        return explicit
    return os.path.join(config.DATA_DIR, "tech_agent.sqlite3")


def _get_calendar_service():
    global _calendar_service
    if _calendar_service is not None:
        return _calendar_service
    try:
        from app.calendar.trading_calendar import TradingCalendarService
        from app.clients.moex_client import MoexClient
        from app.config import get_settings, reload_settings
        from app.storage.db import get_database
        from app.storage.repository import Repository

        os.environ.setdefault("DB_PATH", _tech_db_path())
        reload_settings()
        settings = get_settings()
        repo = Repository(get_database())
        client = MoexClient(settings)

        class _NoSyncClient:
            """Avoid network sync during schedule checks when DB is populated."""

            def __init__(self, inner: MoexClient):
                self._inner = inner

            def fetch_stock_calendar(self, **kwargs):
                return []

            def close(self):
                self._inner.close()

        _calendar_service = TradingCalendarService(repo, _NoSyncClient(client), settings)
    except Exception:
        _calendar_service = False
    return _calendar_service


def _fallback_is_trading_day(d: date) -> bool:
    if d.weekday() < 5:
        return True
    return config.MARKET_SCHEDULE_USE_CALENDAR is False


def _resolve_hours(trade_date: date) -> Tuple[bool, Optional[time], Optional[time], str]:
    if config.MARKET_SCHEDULE_USE_CALENDAR:
        cal = _get_calendar_service()
        if cal and cal is not False:
            try:
                if not cal.is_trading_day(trade_date):
                    return False, None, None, "closed"
                mh = cal.market_hours_for_date(trade_date)
                if mh is None:
                    return False, None, None, "closed"
                return True, mh.open_time, mh.close_time, mh.session_kind
            except Exception:
                pass

    if not _fallback_is_trading_day(trade_date):
        return False, None, None, "closed"

    if trade_date.weekday() >= 5:
        return (
            True,
            _parse_hhmm(config.MARKET_SHORT_OPEN),
            _parse_hhmm(config.MARKET_SHORT_CLOSE),
            "short",
        )
    return (
        True,
        _parse_hhmm(config.MARKET_WEEKDAY_OPEN),
        _parse_hhmm(config.MARKET_WEEKDAY_CLOSE),
        "full",
    )


def session_status(now: Optional[datetime] = None) -> SessionStatus:
    now = _now_msk(now)
    trade_date = now.date()
    is_td, open_t, close_t, kind = _resolve_hours(trade_date)

    if not is_td or open_t is None or close_t is None:
        return SessionStatus(
            trade_date=trade_date,
            is_trading_day=False,
            market_open=None,
            market_close=None,
            session_kind="closed",
            agent_trade_start=None,
            agent_trade_end=None,
            operational_start=None,
            operational_end=None,
        )

    agent_end = _subtract_minutes(close_t, config.AGENT_STOP_BEFORE_CLOSE_MINUTES)
    op_start = _subtract_minutes(open_t, config.AGENT_PREOPEN_MINUTES)

    return SessionStatus(
        trade_date=trade_date,
        is_trading_day=True,
        market_open=open_t,
        market_close=close_t,
        session_kind=kind,
        agent_trade_start=open_t,
        agent_trade_end=agent_end,
        operational_start=op_start,
        operational_end=close_t,
    )


def market_hours_now(now: Optional[datetime] = None) -> SessionStatus:
    return session_status(now)


def _in_time_window(now: datetime, start: Optional[time], end: Optional[time]) -> bool:
    if start is None or end is None:
        return False
    cur = _minutes_since_midnight(now.time())
    return _minutes_since_midnight(start) <= cur <= _minutes_since_midnight(end)


def is_market_open(now: Optional[datetime] = None) -> bool:
    st = session_status(now)
    return _in_time_window(_now_msk(now), st.market_open, st.market_close)


def is_agent_trading_allowed(now: Optional[datetime] = None) -> bool:
    if not config.MARKET_SCHEDULE_ENABLED:
        return _legacy_is_trading_time(now)
    st = session_status(now)
    return _in_time_window(_now_msk(now), st.agent_trade_start, st.agent_trade_end)


def is_trader_operational(now: Optional[datetime] = None) -> bool:
    """Trader worker may run cycles (news/tech); orders gated separately."""
    if not config.MARKET_SCHEDULE_ENABLED:
        return _legacy_is_trading_time(now)
    st = session_status(now)
    return _in_time_window(_now_msk(now), st.operational_start, st.operational_end)


def is_trading_time(now: Optional[datetime] = None) -> bool:
    """Alias: agent may submit orders."""
    return is_agent_trading_allowed(now)


def _legacy_is_trading_time(now: Optional[datetime] = None) -> bool:
    now = _now_msk(now)
    if now.weekday() not in config.TRADING_DAYS:
        return False
    start_h, start_m = config.TRADING_HOURS_START
    end_h, end_m = config.TRADING_HOURS_END
    cur = now.hour * 60 + now.minute
    return start_h * 60 + start_m <= cur <= end_h * 60 + end_m


def time_until_trading(now: Optional[datetime] = None) -> str:
    now = _now_msk(now)
    if is_agent_trading_allowed(now):
        return "0m"

    for day_offset in range(0, 8):
        d = now.date() + timedelta(days=day_offset)
        is_td, open_t, _, _ = _resolve_hours(d)
        if not is_td or open_t is None:
            continue
        target = datetime.combine(d, open_t, tzinfo=MSK)
        if target <= now:
            continue
        delta = target - now
        hours, rem = divmod(int(delta.total_seconds()), 3600)
        return f"{hours}h {rem // 60}m"
    return "unknown"
