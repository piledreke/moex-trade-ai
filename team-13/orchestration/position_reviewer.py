"""Review open positions via EXIT_CHECK."""

from __future__ import annotations

import config
from clients.tech_advisor_client import TechAdvisorClient
from orchestration.schemas import ExitCandidate
from orchestration.signal_fusion import deterministic_priority, is_negative_news
from orchestration.staleness import is_news_stale


class PositionReviewer:
    def build_exit_candidates(
        self,
        positions: dict[str, dict],
        news_signals: dict[str, dict],
        tech_client: TechAdvisorClient,
        portfolio_state: dict,
        prices: dict[str, float],
        risk_alerts: list[dict] | None = None,
    ) -> list[ExitCandidate]:
        cash = float(portfolio_state.get("cash_rub", 0) or 0)
        equity = float(portfolio_state.get("equity_rub", config.INITIAL_CAPITAL) or 0)
        portfolio_snapshot = {
            "cash_rub": cash,
            "equity_rub": equity,
            "positions_value_rub": portfolio_state.get("positions_value_rub", 0),
        }
        candidates: list[ExitCandidate] = []

        for ticker, pos in positions.items():
            qty = int(pos.get("quantity", 0))
            if qty <= 0:
                continue
            ticker = ticker.upper()
            price = prices.get(ticker, 0)
            avg = float(pos.get("avg_price", 0))
            pnl_pct = ((price / avg) - 1) if avg > 0 and price > 0 else 0

            tech = tech_client.exit_check(
                secid=ticker,
                portfolio=config.BOT_NAME,
                portfolio_state=portfolio_snapshot,
                current_position={
                    "quantity": qty,
                    "average_price": avg,
                    "market_value_rub": qty * price,
                    "unrealized_pnl_pct": pnl_pct,
                },
            )

            news = news_signals.get(ticker, {})
            exit_action = tech.get("recommended_action", "HOLD_POSITION")
            priority = deterministic_priority(news or {}, tech)

            force = False
            if exit_action in ("TRIM_POSITION", "EXIT_POSITION") and tech.get("allow_action"):
                force = True
            elif is_negative_news(news) and not is_news_stale(news):
                priority += 0.15
                if tech.get("allow_action", True):
                    force = True
            elif pnl_pct <= -config.MAX_LOSS_THRESHOLD:
                force = True
                tech = {**tech, "recommended_action": "EXIT_POSITION", "allow_action": True}
                priority += 0.25
            elif pnl_pct <= -0.015:
                priority += 0.1
            if risk_alerts:
                for alert in risk_alerts:
                    if alert.get("secid") == ticker and alert.get("action") == "RECOMMEND_SELL":
                        force = True
                        priority += 0.2
                        break

            if not force:
                continue

            sell_qty = int(tech.get("recommended_sell_quantity") or qty)
            if exit_action == "TRIM_POSITION":
                sell_qty = max(1, sell_qty or qty // 2)
            else:
                sell_qty = qty
            sell_qty = min(sell_qty, qty)

            candidates.append(
                ExitCandidate(
                    ticker=ticker,
                    quantity=sell_qty,
                    priority_score=priority,
                    recommended_action=tech.get("recommended_action", "EXIT_POSITION"),
                    tech_payload=tech,
                    news_payload=news,
                    reasoning="; ".join(tech.get("reasons", [])[:2]) or "Exit review",
                )
            )

        candidates.sort(key=lambda c: c.priority_score, reverse=True)
        return candidates[: config.MAX_EXIT_CANDIDATES_PER_SCAN]
