"""Aggressive intraday risk overlays — drawdown, streak cooldown, revenge flip."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import config
from orchestration.schemas import RiskDecision
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))
OPEN_ACTIONS = frozenset({"BUY", "ADD", "SHORT", "ADD_SHORT"})


class AggressiveGuard:
    def __init__(self, ledger: Ledger | None = None):
        self.ledger = ledger or Ledger()

    def check_entry_block(
        self,
        ticker: str,
        action: str,
        portfolio_state: dict,
        *,
        momentum_confirmed: bool = False,
        last_side: str | None = None,
        wake_confirmed: bool = False,
    ) -> RiskDecision | None:
        """Return RiskDecision if blocked, else None (allow downstream checks)."""
        if action not in OPEN_ACTIONS:
            return None
        if not (
            config.ENABLE_AGGRESSIVE_INTRADAY
            or config.AGGRESSIVE_AUTO_KILL_DRAWDOWN
            or config.AGGRESSIVE_RELAXED_COOLDOWNS
        ):
            return None

        ticker = ticker.upper()
        equity = float(portfolio_state.get("equity_rub", 0) or config.INITIAL_CAPITAL)

        bot_until = self.ledger.get_bot_state("bot_cooldown_until")
        if bot_until:
            try:
                until = datetime.fromisoformat(bot_until)
                if datetime.now(MSK) < until:
                    return RiskDecision(
                        allowed=False,
                        reason=f"Bot cooldown until {bot_until}",
                    )
            except ValueError:
                pass

        if self.ledger.is_ticker_entry_blocked(ticker):
            return RiskDecision(
                allowed=False,
                reason=f"{ticker} blocked for rest of day (per-ticker loss limit)",
            )

        if config.AGGRESSIVE_AUTO_KILL_DRAWDOWN or config.ENABLE_AGGRESSIVE_INTRADAY:
            dd_block = self._check_daily_drawdown(equity)
            if dd_block is not None:
                return dd_block

            ticker_dd = self._check_ticker_daily_loss(ticker, portfolio_state)
            if ticker_dd is not None:
                return ticker_dd

        flip_block = self._check_side_flip_revenge(
            ticker, action, last_side=last_side, wake_confirmed=wake_confirmed
        )
        if flip_block is not None:
            return flip_block

        return None

    def _check_daily_drawdown(self, equity: float) -> RiskDecision | None:
        today = datetime.now(MSK).date().isoformat()
        day_key = "day_start_date"
        eq_key = "day_start_equity"
        stored_date = self.ledger.get_bot_state(day_key)
        if stored_date != today or not self.ledger.get_bot_state(eq_key):
            self.ledger.set_bot_state(day_key, today)
            self.ledger.set_bot_state(eq_key, str(equity))
            return None

        start = float(self.ledger.get_bot_state(eq_key) or equity)
        if start <= 0:
            return None
        dd_pct = (equity - start) / start * 100.0
        limit = -abs(config.HARD_DAILY_DRAWDOWN_PCT)
        if dd_pct <= limit:
            self.ledger.set_bot_state("auto_kill_switch", "1")
            return RiskDecision(
                allowed=False,
                reason=(
                    f"Daily drawdown {dd_pct:.2f}% <= {limit:.2f}% — "
                    "auto KILL_SWITCH engaged"
                ),
            )
        return None

    def _check_ticker_daily_loss(
        self, ticker: str, portfolio_state: dict
    ) -> RiskDecision | None:
        positions = portfolio_state.get("positions", {})
        pos = positions.get(ticker, {})
        pnl = float(pos.get("unrealized_pnl_pct", 0) or 0)
        limit = -abs(config.HARD_PER_TICKER_DRAWDOWN_PCT)
        if pnl <= limit:
            self.ledger.block_ticker_entry_until_tomorrow(ticker)
            return RiskDecision(
                allowed=False,
                reason=f"{ticker} unrealized {pnl:.2f}% <= {limit:.2f}%",
            )
        return None

    def _check_side_flip_revenge(
        self,
        ticker: str,
        action: str,
        *,
        last_side: str | None,
        wake_confirmed: bool,
    ) -> RiskDecision | None:
        if wake_confirmed:
            return None
        new_side = "LONG" if action in ("BUY", "ADD") else "SHORT"
        if not last_side or last_side == new_side:
            return None
        last_ts = self.ledger.get_bot_state(f"last_close_side_{ticker}")
        if not last_ts:
            return None
        try:
            closed = datetime.fromisoformat(last_ts)
            mins = config.SAME_TICKER_REVENGE_COOLDOWN_MINUTES
            if datetime.now(MSK) - closed < timedelta(minutes=mins):
                return RiskDecision(
                    allowed=False,
                    reason=(
                        f"Side-flip revenge: {last_side}→{new_side} on {ticker} "
                        f"within {mins}m without confirmation"
                    ),
                )
        except ValueError:
            pass
        return None

    def record_trade_outcome(self, pnl_rub: float, *, won: bool) -> None:
        """Track loss streak for bot-wide cooldown."""
        if not (config.ENABLE_AGGRESSIVE_INTRADAY or config.AGGRESSIVE_AUTO_KILL_DRAWDOWN):
            return
        if won or pnl_rub >= 0:
            self.ledger.set_bot_state("loss_streak", "0")
            return
        streak = int(self.ledger.get_bot_state("loss_streak") or "0") + 1
        self.ledger.set_bot_state("loss_streak", str(streak))
        if streak >= config.LOSS_STREAK_COOLDOWN_COUNT:
            until = (
                datetime.now(MSK)
                + timedelta(minutes=config.LOSS_STREAK_COOLDOWN_MINUTES)
            ).isoformat()
            self.ledger.set_bot_state("bot_cooldown_until", until)
            self.ledger.set_bot_state("loss_streak", "0")

    def is_auto_kill_switch(self) -> bool:
        return self.ledger.get_bot_state("auto_kill_switch") == "1"

    def clear_auto_kill_if_manual_reset(self) -> None:
        if not config.KILL_SWITCH:
            self.ledger.set_bot_state("auto_kill_switch", "0")

    def check_portfolio_exposure(
        self, portfolio_state: dict, additional_cash: float
    ) -> RiskDecision | None:
        equity = float(portfolio_state.get("equity_rub", 0) or 0)
        if equity <= 0:
            return None
        pv = float(portfolio_state.get("positions_value_rub", 0) or 0)
        cap = equity * config.MAX_PORTFOLIO_EXPOSURE_PCT
        if pv + additional_cash > cap:
            return RiskDecision(
                allowed=False,
                reason=(
                    f"Portfolio exposure {pv + additional_cash:.0f} > "
                    f"cap {cap:.0f} ({config.MAX_PORTFOLIO_EXPOSURE_PCT:.0%})"
                ),
            )
        return None
