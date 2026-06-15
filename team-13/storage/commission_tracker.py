"""Commission ledger and daily/hourly budget tracking."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import config
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


class CommissionTracker:
    def __init__(self, ledger: Ledger | None = None):
        self.ledger = ledger or Ledger()

    def _connect(self) -> sqlite3.Connection:
        return self.ledger._connect()

    def record_order_commission(
        self,
        ticker: str,
        side: str,
        order_value_rub: float,
        *,
        cycle_id: str = "",
        gross_pnl_rub: float | None = None,
        net_pnl_rub: float | None = None,
    ) -> float:
        from risk.trading_economics import commission_rub

        commission = commission_rub(order_value_rub)
        ts = datetime.now(MSK).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO commission_ledger
                (ts, ticker, side, order_value_rub, commission_rub, cycle_id,
                 gross_pnl_rub, net_pnl_rub)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    ticker.upper(),
                    side.upper(),
                    order_value_rub,
                    commission,
                    cycle_id,
                    gross_pnl_rub,
                    net_pnl_rub,
                ),
            )
        return commission

    def daily_commission_rub(self) -> float:
        today_start = datetime.now(MSK).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(commission_rub), 0) FROM commission_ledger
                WHERE ts >= ?
                """,
                (today_start,),
            ).fetchone()
        return float(row[0] if row else 0)

    def daily_commission_pct(self, equity: float) -> float:
        if equity <= 0:
            return 0.0
        return self.daily_commission_rub() / equity * 100.0

    def daily_commission_fraction(self, equity: float) -> float:
        if equity <= 0:
            return 0.0
        return self.daily_commission_rub() / equity

    def ticker_commission_rub(self, ticker: str) -> float:
        today_start = datetime.now(MSK).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(commission_rub), 0) FROM commission_ledger
                WHERE ts >= ? AND ticker = ?
                """,
                (today_start, ticker.upper()),
            ).fetchone()
        return float(row[0] if row else 0)

    def ticker_commission_pct(self, ticker: str, equity: float) -> float:
        if equity <= 0:
            return 0.0
        return self.ticker_commission_rub(ticker) / equity * 100.0

    def hourly_ticker_trade_count(self, ticker: str) -> int:
        hour_ago = (datetime.now(MSK) - timedelta(hours=1)).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) FROM commission_ledger
                WHERE ts >= ? AND ticker = ?
                """,
                (hour_ago, ticker.upper()),
            ).fetchone()
        return int(row[0] if row else 0)

    def hourly_ticker_net_pnl(self, ticker: str) -> float:
        hour_ago = (datetime.now(MSK) - timedelta(hours=1)).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(net_pnl_rub), 0) FROM commission_ledger
                WHERE ts >= ? AND ticker = ? AND net_pnl_rub IS NOT NULL
                """,
                (hour_ago, ticker.upper()),
            ).fetchone()
        return float(row[0] if row else 0)

    def is_ticker_churn_blocked(self, ticker: str) -> bool:
        key = f"churn_block_{ticker.upper()}"
        until = self.ledger.get_bot_state(key)
        if not until or not isinstance(until, str):
            return False
        try:
            return datetime.now(MSK) < datetime.fromisoformat(until)
        except ValueError:
            return False

    def update_churn_block(self, ticker: str) -> None:
        count = self.hourly_ticker_trade_count(ticker)
        if count < config.COMMISSION_ANTI_CHURN_TRADES_PER_HOUR:
            return
        if self.hourly_ticker_net_pnl(ticker) >= 0:
            return
        until = (datetime.now(MSK) + timedelta(hours=1)).isoformat()
        self.ledger.set_bot_state(f"churn_block_{ticker.upper()}", until)

    def is_conservative_mode_active(self) -> bool:
        until = self.ledger.get_bot_state("conservative_mode_until")
        if not until or not isinstance(until, str):
            return False
        try:
            return datetime.now(MSK) < datetime.fromisoformat(until)
        except ValueError:
            return False

    def commission_snapshot(self, equity: float) -> dict:
        daily_rub = self.daily_commission_rub()
        budget_frac = config.DAILY_COMMISSION_BUDGET_PCT
        spent_frac = daily_rub / equity if equity > 0 else 0.0
        return {
            "daily_commission_paid_rub": round(daily_rub, 2),
            "daily_commission_spent_pct": round(spent_frac * 100.0, 3),
            "daily_commission_budget_remaining_pct": round(
                max(0.0, (budget_frac - spent_frac) * 100.0), 3
            ),
            "conservative_mode": self.is_conservative_mode_active(),
        }
