"""Daily trade budget (soft/hard limits)."""

from __future__ import annotations

import config
from storage.ledger import Ledger


class TradeBudget:
    def __init__(self, arena_trades_today: int, ledger: Ledger | None = None):
        self.arena_trades_today = int(arena_trades_today or 0)
        self.ledger = ledger
        if ledger is not None:
            self.trades_today = max(self.arena_trades_today, ledger.count_trades_today())
        else:
            self.trades_today = self.arena_trades_today
        self.soft_limit = config.SOFT_DAILY_TRADE_LIMIT
        self.hard_limit = config.HARD_DAILY_TRADE_LIMIT

    @property
    def remaining_soft(self) -> int:
        return max(0, self.soft_limit - self.trades_today)

    @property
    def remaining_hard(self) -> int:
        return max(0, self.hard_limit - self.trades_today)

    def allow_trade(self) -> tuple[bool, str]:
        if self.trades_today >= self.hard_limit:
            return False, f"Hard daily trade limit reached ({self.hard_limit})"
        if self.trades_today >= self.soft_limit:
            return False, f"Soft daily trade limit reached ({self.soft_limit})"
        return True, "ok"

    def summary(self) -> str:
        return (
            f"trades_today={self.trades_today} "
            f"remaining_soft={self.remaining_soft} "
            f"remaining_hard={self.remaining_hard}"
        )
