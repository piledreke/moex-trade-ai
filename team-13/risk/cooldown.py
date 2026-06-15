"""Per-ticker trade cooldown tracking."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

import config
from orchestration.schemas import RiskDecision
from storage.ledger import Ledger


class CooldownManager:
    def __init__(self, ledger: Ledger | None = None):
        self.ledger = ledger or Ledger()
        self.buy_minutes = config.BUY_COOLDOWN_MINUTES
        self.sell_minutes = config.SELL_COOLDOWN_MINUTES
        self.max_per_ticker_day = config.SAME_TICKER_MAX_TRADES_PER_DAY

    def allow_buy(
        self, ticker: str, *, momentum_confirmed: bool = False
    ) -> RiskDecision:
        return self._check(
            ticker, "BUY", self.buy_minutes, momentum_confirmed=momentum_confirmed
        )

    def allow_sell(self, ticker: str) -> RiskDecision:
        return self._check(ticker, "SELL", self.sell_minutes)

    def _check(
        self,
        ticker: str,
        side: str,
        minutes: int,
        *,
        momentum_confirmed: bool = False,
    ) -> RiskDecision:
        ticker = ticker.upper()
        count_today = self.ledger.count_ticker_trades_today(ticker)
        if count_today >= self.max_per_ticker_day:
            return RiskDecision(
                allowed=False,
                reason=(
                    f"Same-ticker daily limit ({self.max_per_ticker_day}) "
                    f"reached for {ticker}"
                ),
            )

        skip_time = (
            side == "BUY"
            and config.ENABLE_AGGRESSIVE_INTRADAY
            and config.AGGRESSIVE_RELAXED_COOLDOWNS
            and momentum_confirmed
        )
        last_ts = self.ledger.last_trade_ts(ticker, side)
        if last_ts and not skip_time:
            last_dt = datetime.fromisoformat(last_ts)
            if datetime.now() - last_dt < timedelta(minutes=minutes):
                return RiskDecision(
                    allowed=False,
                    reason=f"{side} cooldown active for {ticker} ({minutes} min)",
                )

        return RiskDecision(allowed=True, reason="Cooldown OK")
