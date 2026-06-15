"""Hard risk limits — LLM cannot override."""

from __future__ import annotations

import math

import config
from agents.schemas import TradeIntent, ValidatedTradeDecision
from orchestration.schemas import RiskDecision, TradeCandidate
from portfolio_state import is_long_position, is_short_position
from risk.trade_budget import TradeBudget


class RiskGovernor:
    def __init__(self, trade_budget: TradeBudget | None = None):
        self.trade_budget = trade_budget

    def evaluate_buy(self, candidate: TradeCandidate, portfolio: dict) -> RiskDecision:
        cash = float(portfolio.get("cash_rub", 0) or 0)
        equity = float(portfolio.get("equity_rub", config.INITIAL_CAPITAL) or 0)
        positions = portfolio.get("positions", {})
        ticker = candidate.ticker.upper()
        price = float((portfolio.get("prices") or {}).get(ticker, 0) or 0)

        if self.trade_budget:
            ok, reason = self.trade_budget.allow_trade()
            if not ok:
                return RiskDecision(allowed=False, reason=reason)

        if not portfolio.get("_allow_buys", True):
            return RiskDecision(allowed=False, reason="Buys blocked by session/regime")

        tech = candidate.tech_payload or {}
        if not tech.get("allow_action", True) and tech.get("recommended_action") not in ("BUY", "WAIT"):
            return RiskDecision(allowed=False, reason="Tech advisor veto")

        giga = (portfolio.get("_giga_momentum") or {}).get(ticker, {})
        if config.ENABLE_GIGA_MOMENTUM_VETO:
            pct = giga.get("total_rank_percentile")
            if pct is not None and float(pct) <= config.GIGA_MOMENTUM_VETO_BOTTOM_PCT:
                return RiskDecision(
                    allowed=False,
                    reason=f"Giga momentum bottom veto (percentile={pct})",
                )
        spread_q80 = giga.get("spread_bbo_q80")
        if spread_q80 is not None and float(spread_q80) > config.GIGA_SPREAD_Q80_MAX:
            return RiskDecision(
                allowed=False,
                reason=f"Giga spread q80 veto ({spread_q80})",
            )

        open_positions = sum(
            1 for p in positions.values() if int(p.get("quantity", 0) or 0) != 0
        )
        if ticker not in positions and open_positions >= config.MAX_OPEN_POSITIONS:
            return RiskDecision(allowed=False, reason="Max open positions reached")

        max_single = self._max_single_order_cash(equity)
        min_order = config.MIN_ORDER_CASH_RUB
        desired_cash = float(candidate.cash_rub or 0)
        if desired_cash <= 0:
            desired_cash = min(max_single, cash * 0.5)
        desired_cash = min(desired_cash, max_single, cash * (1 - config.MIN_CASH_PCT))

        if desired_cash < min_order:
            return RiskDecision(
                allowed=False,
                reason=f"Below MIN_ORDER_CASH_RUB ({min_order:.0f})",
            )

        pos = positions.get(ticker, {})
        current_value = int(pos.get("quantity", 0) or 0) * price if price else 0
        max_position_value = equity * config.MAX_POSITION_PCT
        if current_value + desired_cash > max_position_value + 1:
            desired_cash = max(0, max_position_value - current_value)
            if desired_cash < min_order:
                return RiskDecision(allowed=False, reason="Position size cap exceeded")

        qty = int(desired_cash / price) if price > 0 else 0
        if qty <= 0 and price > 0:
            return RiskDecision(allowed=False, reason="Quantity rounds to zero")

        return RiskDecision(
            allowed=True,
            reason="approved",
            adjusted_quantity=qty,
            adjusted_cash_rub=desired_cash,
        )

    def evaluate_sell(self, candidate: TradeCandidate, portfolio: dict) -> RiskDecision:
        ticker = candidate.ticker.upper()
        positions = portfolio.get("positions", {})
        pos = positions.get(ticker, {})
        qty_avail = int(pos.get("quantity", 0) or 0)
        tech = candidate.tech_payload or {}

        if self.trade_budget:
            ok, reason = self.trade_budget.allow_trade()
            if not ok:
                return RiskDecision(allowed=False, reason=reason)

        intent = (tech.get("intent_action") or tech.get("recommended_action") or "").upper()
        if is_short_position(pos) and intent in ("COVER", "COVER_SHORT"):
            sell_qty = min(candidate.quantity or qty_avail, qty_avail)
            if sell_qty <= 0:
                return RiskDecision(allowed=False, reason="No short to cover")
            candidate.action = "BUY"
            return RiskDecision(
                allowed=True,
                reason="cover short",
                adjusted_quantity=sell_qty,
            )

        if not is_long_position(pos) and qty_avail <= 0:
            return RiskDecision(allowed=False, reason="No long position to sell")

        sell_qty = candidate.quantity or qty_avail
        sell_qty = min(int(sell_qty), qty_avail)
        if sell_qty <= 0:
            return RiskDecision(allowed=False, reason="Invalid sell quantity")

        return RiskDecision(
            allowed=True,
            reason="approved",
            adjusted_quantity=sell_qty,
        )

    def validate_trade_intent(
        self,
        intent: TradeIntent,
        portfolio_state: dict,
        *,
        algopack_stale: bool,
        marketdata_stale: bool,
    ) -> ValidatedTradeDecision:
        secid = intent.secid.upper()
        action = intent.action
        original_cash = intent.cash_rub
        original_qty = intent.quantity

        if algopack_stale or marketdata_stale:
            return ValidatedTradeDecision(
                intent_id=intent.intent_id,
                secid=secid,
                action="HOLD",
                intent_action=action,
                status="rejected",
                rejection_reason="Stale market data",
                reasoning=intent.reasoning,
                source_agent_thesis=intent.source_agent_thesis,
            )

        exec_action = self._map_execution_action(action, portfolio_state, secid)
        if exec_action == "HOLD":
            return ValidatedTradeDecision(
                intent_id=intent.intent_id,
                secid=secid,
                action="HOLD",
                intent_action=action,
                status="rejected",
                rejection_reason="No executable action",
                reasoning=intent.reasoning,
                source_agent_thesis=intent.source_agent_thesis,
            )

        if exec_action == "BUY":
            candidate = TradeCandidate(
                decision_id=intent.intent_id,
                action="BUY",
                ticker=secid,
                quantity=0,
                cash_rub=float(intent.cash_rub or 0),
                confidence=0.7,
                priority_score=0.7,
                reasoning=intent.reasoning,
                tech_payload={
                    "allow_action": True,
                    "recommended_action": "BUY",
                    "expected_target_move_pct": intent.expected_target_move_pct,
                    "expected_stop_loss_pct": intent.expected_stop_loss_pct,
                    "win_probability": intent.win_probability,
                },
            )
            rd = self.evaluate_buy(candidate, portfolio_state)
            if not rd.allowed:
                return ValidatedTradeDecision(
                    intent_id=intent.intent_id,
                    secid=secid,
                    action="HOLD",
                    intent_action=action,
                    status="rejected",
                    rejection_reason=rd.reason,
                    original_cash_rub=original_cash,
                    reasoning=intent.reasoning,
                    source_agent_thesis=intent.source_agent_thesis,
                )
            status = "adjusted" if rd.adjusted_cash_rub != original_cash else "approved"
            return ValidatedTradeDecision(
                intent_id=intent.intent_id,
                secid=secid,
                action="BUY",
                intent_action=action,
                cash_rub=rd.adjusted_cash_rub,
                quantity=rd.adjusted_quantity,
                priority=intent.priority,
                status=status,
                original_cash_rub=original_cash,
                adjustment_reason=rd.reason if status == "adjusted" else None,
                reasoning=intent.reasoning,
                source_agent_thesis=intent.source_agent_thesis,
            )

        candidate = TradeCandidate(
            decision_id=intent.intent_id,
            action="SELL",
            ticker=secid,
            quantity=int(intent.quantity or 0),
            cash_rub=0,
            confidence=0.7,
            priority_score=0.7,
            reasoning=intent.reasoning,
            tech_payload={"intent_action": action, "recommended_action": action},
        )
        rd = self.evaluate_sell(candidate, portfolio_state)
        if not rd.allowed:
            return ValidatedTradeDecision(
                intent_id=intent.intent_id,
                secid=secid,
                action="HOLD",
                intent_action=action,
                status="rejected",
                rejection_reason=rd.reason,
                original_quantity=original_qty,
                reasoning=intent.reasoning,
                source_agent_thesis=intent.source_agent_thesis,
            )
        final_action = "BUY" if candidate.action == "BUY" else "SELL"
        return ValidatedTradeDecision(
            intent_id=intent.intent_id,
            secid=secid,
            action=final_action,
            intent_action=action,
            quantity=rd.adjusted_quantity,
            priority=intent.priority,
            status="approved",
            original_quantity=original_qty,
            reasoning=intent.reasoning,
            source_agent_thesis=intent.source_agent_thesis,
        )

    @staticmethod
    def _max_single_order_cash(equity: float) -> float:
        by_pct = equity * config.MAX_SINGLE_ORDER_PCT
        cap = config.MAX_SINGLE_ORDER_CASH_RUB
        if cap and cap > 0:
            return min(by_pct, cap)
        return by_pct

    @staticmethod
    def _map_execution_action(action: str, portfolio: dict, secid: str) -> str:
        action = action.upper()
        pos = portfolio.get("positions", {}).get(secid, {})
        if action in ("BUY", "ADD", "SHORT", "ADD_SHORT"):
            if action.startswith("SHORT") and not config.ENABLE_SHORT_TRADING:
                return "HOLD"
            return "BUY"
        if action in ("TRIM", "EXIT", "COVER", "TRIM_SHORT"):
            if action in ("COVER", "TRIM_SHORT") and is_short_position(pos):
                return "BUY"
            if is_long_position(pos) or int(pos.get("quantity", 0) or 0) > 0:
                return "SELL"
            return "HOLD"
        return "HOLD"
