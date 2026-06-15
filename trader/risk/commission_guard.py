"""Pre-trade commission economics checks — always active."""

from __future__ import annotations

from typing import Any

import config
from orchestration.schemas import RiskDecision
from risk import trading_economics as te
from storage.commission_tracker import CommissionTracker


OPEN_ACTIONS = frozenset({"BUY", "ADD", "SHORT", "ADD_SHORT"})
EXIT_ACTIONS = frozenset({"TRIM", "EXIT", "COVER", "TRIM_SHORT"})


class CommissionGuard:
    def __init__(self, tracker: CommissionTracker | None = None):
        self.tracker = tracker or CommissionTracker()

    def check_entry(
        self,
        ticker: str,
        action: str,
        portfolio_state: dict,
        *,
        thesis_payload: dict[str, Any] | None = None,
    ) -> RiskDecision | None:
        if action not in OPEN_ACTIONS:
            return None

        ticker = ticker.upper()
        equity = float(
            portfolio_state.get("equity_rub", 0) or config.INITIAL_CAPITAL
        )
        thesis_payload = thesis_payload or {}

        if self.tracker.is_conservative_mode_active():
            if action in ("BUY", "ADD", "SHORT", "ADD_SHORT"):
                tier_cash = float(thesis_payload.get("desired_cash_rub") or 0)
                if tier_cash < config.DEFAULT_STRONG_ORDER_CASH_RUB * 0.99:
                    return RiskDecision(
                        allowed=False,
                        reason="Conservative mode — only STRONG-tier entries allowed",
                    )

        target = thesis_payload.get("expected_target_move_pct")
        stop = thesis_payload.get("expected_stop_loss_pct")
        if target is None or stop is None:
            return RiskDecision(
                allowed=False,
                reason="Entry requires explicit expected_target_move_pct and expected_stop_loss_pct",
            )

        if te._to_pct_points(float(target)) < te.min_profitable_move_pct_points():
            return RiskDecision(
                allowed=False,
                reason=(
                    f"target_move {te._to_pct_points(float(target)):.2f}% < min "
                    f"{te.min_profitable_move_pct_points():.2f}% (commission)"
                ),
            )

        if te.stop_too_tight(float(stop)):
            return RiskDecision(
                allowed=False,
                reason=(
                    f"stop_loss too tight vs {te.round_trip_cost_pct_points() * 2:.2f}% "
                    f"(2x round-trip commission)"
                ),
            )

        wp = float(
            thesis_payload.get("win_probability")
            or thesis_payload.get("confidence")
            or 0.5
        )
        ev = te.expected_net_after_commission(float(target), float(stop), wp)
        if ev < 0:
            return RiskDecision(
                allowed=False,
                reason=f"Negative expected value after commission: {ev:.3f}%",
            )

        if equity > 0:
            spent_frac = self.tracker.daily_commission_fraction(equity)
            if spent_frac >= config.DAILY_COMMISSION_BUDGET_PCT:
                return RiskDecision(
                    allowed=False,
                    reason=(
                        f"Daily commission budget exhausted "
                        f"({spent_frac * 100:.2f}% >= "
                        f"{config.DAILY_COMMISSION_BUDGET_PCT * 100:.1f}%)"
                    ),
                )
            ticker_frac = self.tracker.ticker_commission_rub(ticker) / equity
            if ticker_frac >= config.PER_TICKER_COMMISSION_BUDGET_PCT:
                return RiskDecision(
                    allowed=False,
                    reason=(
                        f"{ticker} per-ticker commission budget "
                        f"({ticker_frac * 100:.2f}%) exceeded"
                    ),
                )

        if self.tracker.is_ticker_churn_blocked(ticker):
            return RiskDecision(
                allowed=False,
                reason=f"{ticker} anti-churn block (hourly net negative)",
            )

        return None

    def thesis_payload_from_intent(self, intent: Any, tech_payload: dict | None = None) -> dict:
        tech = tech_payload or {}
        return {
            "expected_target_move_pct": getattr(
                intent, "expected_target_move_pct", None
            )
            or tech.get("expected_target_move_pct"),
            "expected_stop_loss_pct": getattr(
                intent, "expected_stop_loss_pct", None
            )
            or tech.get("expected_stop_loss_pct"),
            "win_probability": getattr(intent, "win_probability", None)
            or tech.get("win_probability")
            or tech.get("confidence"),
            "desired_cash_rub": getattr(intent, "cash_rub", None)
            or tech.get("desired_cash_rub"),
        }
