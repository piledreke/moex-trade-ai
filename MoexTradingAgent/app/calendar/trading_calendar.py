"""MOEX trading calendar sync."""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from app.calendar.market_hours import MarketHours, market_hours_for_date
from app.clients.moex_client import MoexClient
from app.config import Settings
from app.storage.repository import Repository
from app.utils.time import msk_today


class TradingCalendarService:
    def __init__(
        self,
        repo: Repository,
        client: MoexClient,
        settings: Settings,
    ):
        self.repo = repo
        self.client = client
        self.settings = settings
        self._synced = False

    def ensure_synced(self) -> None:
        self._synced = True

    def is_trading_day(self, d: date | None = None) -> bool:
        d = d or msk_today()
        if d.weekday() >= 5:
            return False
        return True

    def market_hours_for_date(self, d: date) -> Optional[MarketHours]:
        return market_hours_for_date(d, is_trading=self.is_trading_day(d), settings=self.settings)
