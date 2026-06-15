"""Single path to ArenaGo order submission."""

from __future__ import annotations

import math

import config
from agents.schemas import ValidatedTradeDecision
from logger_setup import log
from orchestration.schemas import TradeDecision
from storage.ledger import Ledger


class ExecutionGateway:
    def __init__(self, arena_client, ledger: Ledger | None = None):
        self.arena = arena_client
        self.ledger = ledger or Ledger()

    @staticmethod
    def from_validated(
        validated: list[ValidatedTradeDecision],
        prices: dict[str, float],
    ) -> list[TradeDecision]:
        out: list[TradeDecision] = []
        for v in validated:
            if v.action == "HOLD" or v.status == "rejected":
                continue
            ticker = v.secid.upper()
            price = float(prices.get(ticker, 0) or 0)
            qty = int(v.quantity or 0)
            cash = float(v.cash_rub or 0)
            if v.action == "BUY" and qty <= 0 and price > 0 and cash > 0:
                qty = max(1, int(cash / price))
            if qty <= 0:
                continue
            out.append(
                TradeDecision(
                    decision_id=v.intent_id,
                    action=v.action,
                    ticker=ticker,
                    quantity=qty,
                    cash_rub=cash,
                    confidence=0.7,
                    reasoning=v.reasoning or v.source_agent_thesis,
                    risk_payload={"status": v.status},
                    status=v.status,
                    final_reason=v.adjustment_reason or v.rejection_reason or "",
                )
            )
        return out

    def execute(self, decisions: list[TradeDecision], prices: dict[str, float]) -> list[dict]:
        results: list[dict] = []
        for d in decisions:
            if d.action == "HOLD":
                results.append({"skipped": True})
                continue
            if config.DRY_RUN or config.KILL_SWITCH:
                log.info(
                    f"DRY_RUN: would {d.action} {d.ticker} qty={d.quantity} "
                    f"cash={d.cash_rub:.0f}"
                )
                self.ledger.save_decision(
                    decision_id=d.decision_id,
                    ticker=d.ticker,
                    action=d.action,
                    quantity=d.quantity,
                    cash_rub=d.cash_rub,
                    status="dry_run",
                    final_reason="DRY_RUN",
                )
                results.append({"dry_run": True, "success": True, "decision": d.to_dict()})
                continue

            price = float(prices.get(d.ticker, 0) or 0)
            qty = d.quantity
            if d.action == "BUY" and qty <= 0 and price > 0 and d.cash_rub > 0:
                qty = max(1, int(d.cash_rub / price))

            if d.action == "BUY":
                result = self.arena.buy(d.ticker, qty)
            elif d.action == "SELL":
                result = self.arena.sell(d.ticker, qty)
            else:
                results.append({"skipped": True})
                continue

            self.ledger.save_decision(
                decision_id=d.decision_id,
                ticker=d.ticker,
                action=d.action,
                quantity=qty,
                cash_rub=d.cash_rub,
                status="executed" if result.get("success") else "failed",
                final_reason=str(result.get("error", "")),
            )
            results.append(result)
        return results
