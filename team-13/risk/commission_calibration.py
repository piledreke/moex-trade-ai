"""Hourly commission economics auto-calibration."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import config
from storage.commission_tracker import CommissionTracker
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


class CommissionCalibration:
    def __init__(self, ledger: Ledger | None = None):
        self.ledger = ledger or Ledger()
        self.tracker = CommissionTracker(self.ledger)

    def run_hourly(self, equity: float) -> dict:
        if not config.COMMISSION_AUTO_CALIBRATION:
            return {"skipped": True}

        hour_ago = (datetime.now(MSK) - timedelta(hours=1)).isoformat()
        with self.tracker._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(commission_rub), 0),
                    COALESCE(SUM(gross_pnl_rub), 0),
                    COALESCE(SUM(net_pnl_rub), 0),
                    COUNT(*)
                FROM commission_ledger WHERE ts >= ?
                """,
                (hour_ago,),
            ).fetchone()
        commissions = float(row[0] if row else 0)
        gross = float(row[1] if row else 0)
        net = float(row[2] if row else 0)
        count = int(row[3] if row else 0)

        actions: list[str] = []
        streak_key = "commission_neg_net_streak"
        streak = int(self.ledger.get_bot_state(streak_key) or "0")

        if equity > 0 and gross > 0 and net < 0:
            streak += 1
            actions.append("hourly net<0 with gross>0")
        else:
            streak = 0
        self.ledger.set_bot_state(streak_key, str(streak))

        if streak >= 3:
            adj = float(self.ledger.get_bot_state("adjusted_min_profitable_move_pct") or "0")
            base = config.ARENA_MIN_PROFITABLE_MOVE_PCT * 100.0
            new_adj = adj + 0.05 if adj else base + 0.05
            self.ledger.set_bot_state("adjusted_min_profitable_move_pct", str(new_adj))
            actions.append(f"raised min_profitable_move to {new_adj:.2f}%")

        if count > 30 and net < 0:
            cur = int(self.ledger.get_bot_state("adjusted_max_trades_per_cycle") or "0")
            base = cur or config.MAX_TRADES_PER_CYCLE
            if base > 1:
                self.ledger.set_bot_state(
                    "adjusted_max_trades_per_cycle", str(max(1, base - 1))
                )
                actions.append(f"lowered max_trades_per_cycle to {max(1, base - 1)}")

        if equity > 0 and commissions / equity > 0.01:
            until = (datetime.now(MSK) + timedelta(minutes=30)).isoformat()
            self.ledger.set_bot_state("conservative_mode_until", until)
            actions.append("conservative_mode 30m")

        self.ledger.set_bot_state("last_commission_calibration_ts", datetime.now(MSK).isoformat())
        return {
            "hourly_commissions": commissions,
            "hourly_gross_pnl": gross,
            "hourly_net_pnl": net,
            "hourly_trade_count": count,
            "actions": actions,
        }
