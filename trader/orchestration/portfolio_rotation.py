"""Rotate weak positions into stronger buy candidates."""

from __future__ import annotations

import config
from orchestration.schemas import ExitCandidate, TradeCandidate, TradeDecision
from orchestration.signal_fusion import composite_score


class PortfolioRotationEngine:
    def build_rotation_plan(
        self,
        exit_candidates: list[ExitCandidate],
        buy_candidates: list[TradeCandidate],
        portfolio_state: dict,
        positions: dict[str, dict],
        prices: dict[str, float],
    ) -> list[TradeDecision]:
        if not config.ENABLE_PORTFOLIO_ROTATION:
            return []

        weak_exits: list[tuple[ExitCandidate, float]] = []
        for ex in exit_candidates:
            tech = ex.tech_payload
            news = ex.news_payload
            tech_score = float(tech.get("technical_score", 0) or 0)
            ticker = ex.ticker
            pos = positions.get(ticker, {})
            avg = float(pos.get("avg_price", 0))
            price = prices.get(ticker, 0)
            pnl_pct = ((price / avg) - 1) if avg > 0 and price > 0 else 0
            weak = (
                tech_score < 45
                or ex.recommended_action in ("TRIM_POSITION", "EXIT_POSITION")
                or (news.get("signal") or "").upper() in ("NEGATIVE", "STRONG_NEGATIVE")
                or pnl_pct < -0.015
            )
            if weak:
                weak_exits.append((ex, composite_score(news, tech)))

        strong_buys: list[tuple[TradeCandidate, float]] = []
        for buy in buy_candidates:
            tech = buy.tech_payload
            score = float(tech.get("technical_score", 0) or 0)
            if buy.action != "BUY" or not buy.tech_payload.get("allow_action"):
                continue
            if score >= config.MIN_BUY_SCORE_WITH_NEWS or (
                config.ENABLE_TECHNICAL_ONLY_BUYS
                and score >= config.MIN_BUY_SCORE_FOR_TECH_ONLY
            ):
                strong_buys.append(
                    (buy, composite_score(buy.news_payload, tech))
                )

        if not weak_exits or not strong_buys:
            return []

        weak_exits.sort(key=lambda x: x[1])
        strong_buys.sort(key=lambda x: x[1], reverse=True)
        weakest_score = weak_exits[0][1]
        strongest = strong_buys[0]
        gap = strongest[1] - weakest_score
        if gap < config.MIN_ROTATION_SCORE_GAP:
            return []

        decisions: list[TradeDecision] = []
        weak_ex, _ = weak_exits[0]
        decisions.append(
            TradeDecision(
                decision_id=TradeCandidate.new_id(),
                action="SELL",
                ticker=weak_ex.ticker,
                quantity=weak_ex.quantity,
                cash_rub=0,
                confidence=float(weak_ex.tech_payload.get("confidence", 0.6)),
                reasoning=f"Rotation sell (gap={gap:.1f})",
                news_payload=weak_ex.news_payload,
                tech_payload=weak_ex.tech_payload,
                final_reason="portfolio_rotation",
            )
        )
        b = strongest[0]
        decisions.append(
            TradeDecision(
                decision_id=b.decision_id,
                action="BUY",
                ticker=b.ticker,
                quantity=b.quantity,
                cash_rub=b.cash_rub,
                confidence=b.confidence,
                reasoning=f"Rotation buy (gap={gap:.1f}): {b.reasoning}",
                news_payload=b.news_payload,
                tech_payload=b.tech_payload,
                final_reason="portfolio_rotation",
            )
        )
        return decisions
