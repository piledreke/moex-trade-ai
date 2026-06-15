"""Deterministic candidate builder — universe scan, position review, rotation."""

from __future__ import annotations

import config
from clients.tech_advisor_client import TechAdvisorClient
from logger_setup import log
from orchestration.portfolio_rotation import PortfolioRotationEngine
from orchestration.position_reviewer import PositionReviewer
from orchestration.schemas import TradeCandidate
from orchestration.signal_fusion import deterministic_priority, is_positive_news
from orchestration.staleness import is_news_stale, is_tech_stale
from orchestration.agent_trace import AgentTrace
from orchestration.universe_scanner import UniverseScanner
from risk.cooldown import CooldownManager
from risk.entry_gates import (
    compute_live_regime,
    effective_min_buy_score,
    entry_window_allows,
    tech_passes_regime,
)
from risk.risk_governor import RiskGovernor
from risk.trade_budget import TradeBudget
from storage.ledger import Ledger


def tech_approves_buy(tech: dict) -> bool:
    """True when /advice allows opening a buy (strict BUY or aggressive tech-only WAIT)."""
    action = (tech.get("recommended_action") or tech.get("action") or "").upper()
    tech_score = float(tech.get("technical_score", 0) or 0)
    conf = float(tech.get("confidence", 0) or 0)
    min_conf = config.MIN_TECH_CONFIDENCE

    if action == "BUY" and tech.get("allow_action", False) and conf >= min_conf:
        return True

    if (
        config.ENABLE_TECHNICAL_ONLY_BUYS
        and tech_score >= config.MIN_BUY_SCORE_FOR_TECH_ONLY
        and action in ("BUY", "WAIT")
        and conf >= min_conf * 0.85
    ):
        return True

    return False


class DecisionEngine:
    def __init__(
        self,
        tech_client: TechAdvisorClient,
        risk_governor: RiskGovernor,
        cooldown: CooldownManager,
        trade_budget: TradeBudget,
        ledger: Ledger | None = None,
        trace: AgentTrace | None = None,
    ):
        self.tech = tech_client
        self.risk = risk_governor
        self.cooldown = cooldown
        self.trade_budget = trade_budget
        self.ledger = ledger
        self.trace = trace
        self.scanner = UniverseScanner(ledger)
        self.reviewer = PositionReviewer()
        self.rotation = PortfolioRotationEngine()

    @staticmethod
    def _news_as_dict(news_signals: dict[str, dict] | list[dict]) -> dict[str, dict]:
        if isinstance(news_signals, dict):
            return {k.upper(): v for k, v in news_signals.items()}
        out: dict[str, dict] = {}
        for s in news_signals:
            t = (s.get("ticker") or "").upper()
            if t:
                out[t] = s
        return out

    def build_cycle_decisions(
        self,
        portfolio_state: dict,
        news_signals: dict[str, dict] | list[dict],
        tech_recommendations: dict[str, dict],
        prices: dict[str, float],
        risk_alerts: list[dict] | None = None,
        in_session: bool = True,
    ) -> tuple[list[TradeCandidate], list[TradeCandidate]]:
        news_by = self._news_as_dict(news_signals)
        portfolio_state = {**portfolio_state, "prices": prices}
        positions = portfolio_state.get("positions", {})
        equity = float(portfolio_state.get("equity_rub", config.INITIAL_CAPITAL) or 0)
        cash = float(portfolio_state.get("cash_rub", 0) or 0)
        intended_cash = min(
            equity * config.MAX_SINGLE_ORDER_PCT,
            cash * 0.9,
            config.DEFAULT_ORDER_CASH_RUB * 2,
        )
        if intended_cash < config.DEFAULT_ORDER_CASH_RUB:
            intended_cash = min(cash * 0.5, config.DEFAULT_ORDER_CASH_RUB)

        portfolio_snapshot = {
            "cash_rub": cash,
            "equity_rub": equity,
            "positions_value_rub": portfolio_state.get("positions_value_rub", 0),
            "daily_trades_count": self.trade_budget.trades_today,
        }

        tech_stale_global = not tech_recommendations and self.tech.health().get("status") == "error"
        candidates: list[TradeCandidate] = []

        if self.trace:
            self.trace.say(
                "orchestrator",
                f"Старт цикла: universe={len(config.TICKERS)} тикеров, "
                f"позиций={sum(1 for p in positions.values() if int(p.get('quantity', 0)) > 0)}.",
                event_type="cycle_start",
            )

        # 1. Exit review for all open positions
        exit_previews = self.reviewer.build_exit_candidates(
            positions, news_by, self.tech, portfolio_state, prices, risk_alerts
        )
        for ex in exit_previews:
            if self.trace:
                self.trace.exit_check_result(ex.ticker, ex.tech_payload)
            candidates.append(
                TradeCandidate(
                    decision_id=TradeCandidate.new_id(),
                    action="SELL",
                    ticker=ex.ticker,
                    quantity=ex.quantity,
                    cash_rub=0,
                    confidence=float(ex.tech_payload.get("confidence", 0.6)),
                    priority_score=ex.priority_score + (
                        0.3 if ex.tech_payload.get("exit_urgency") == "HIGH" else 0
                    ),
                    reasoning=ex.reasoning,
                    news_payload=ex.news_payload,
                    tech_payload=ex.tech_payload,
                )
            )

        # 2. Universe buy shortlist + BUY_CHECK
        if in_session and not config.KILL_SWITCH and not tech_stale_global:
            regime = compute_live_regime(tech_recommendations)
            window_ok, window_reason = entry_window_allows()
            if not window_ok:
                if self.trace:
                    self.trace.say(
                        "orchestrator",
                        f"Новые BUY пропущены: {window_reason}.",
                        event_type="entry_gate",
                    )
            elif not regime.allow_new_longs and self.trace:
                self.trace.say(
                    "orchestrator",
                    f"Режим рынка {regime.label}: новые long заблокированы "
                    f"(breadth_below_vwap={regime.breadth_below_vwap:.0%}, "
                    f"avg_score={regime.avg_technical_score:.1f}).",
                    event_type="regime_block",
                )

            buys_today = (
                self.ledger.count_buys_today() if self.ledger else 0
            )

            if config.ENABLE_UNIVERSE_SCAN and window_ok and regime.allow_new_longs:
                shortlist = self.scanner.build_buy_shortlist(
                    config.TICKERS, news_by, tech_recommendations, portfolio_state
                )
                if self.trace:
                    self.trace.say(
                        "universe_scanner",
                        f"Shortlist: {len(shortlist)} тикеров для BUY_CHECK "
                        f"(из {len(config.TICKERS)}).",
                        event_type="shortlist",
                        payload={
                            "tickers": [p.ticker for p in shortlist],
                            "scores": [p.composite_score for p in shortlist],
                        },
                    )
            elif window_ok and regime.allow_new_longs:
                shortlist = []
                for t, sig in news_by.items():
                    if is_positive_news(sig) and float(sig.get("confidence", 0)) >= config.MIN_NEWS_CONFIDENCE:
                        from orchestration.schemas import BuyCandidatePreview
                        from orchestration.signal_fusion import composite_score

                        shortlist.append(
                            BuyCandidatePreview(
                                ticker=t,
                                composite_score=composite_score(sig, tech_recommendations.get(t, {})),
                                news_signal=sig,
                                tech_recommendation=tech_recommendations.get(t, {}),
                            )
                        )
            else:
                shortlist = []

            for preview in shortlist:
                if buys_today >= config.MAX_NEW_BUY_ENTRIES_PER_DAY:
                    break
                ticker = preview.ticker
                news = preview.news_signal
                if is_news_stale(news) and is_positive_news(news):
                    continue
                tech_rec = preview.tech_recommendation
                if tech_rec and is_tech_stale(tech_rec) and not tech_rec.get("recommended_action"):
                    continue

                pos = positions.get(ticker, {})
                current_position = None
                if pos and int(pos.get("quantity", 0)) > 0:
                    current_position = {
                        "quantity": pos["quantity"],
                        "average_price": pos.get("avg_price", 0),
                    }

                news_score = float(news.get("weighted_sentiment", 0))
                news_reason = (
                    f"Telegram: {news.get('signal')}, "
                    f"{news.get('posts_count', 0)} posts, "
                    f"max importance {news.get('max_importance', 0)}"
                )
                tech = self.tech.buy_check(
                    secid=ticker,
                    portfolio=config.BOT_NAME,
                    news_score=news_score,
                    news_confidence=float(news.get("confidence", 0)),
                    news_reason=news_reason,
                    intended_cash_rub=intended_cash,
                    portfolio_state=portfolio_snapshot,
                    current_position=current_position,
                )
                if self.trace:
                    self.trace.buy_check_result(ticker, tech, news)

                if not tech_approves_buy(tech):
                    if self.ledger:
                        self.ledger.save_scan_result(
                            ticker=ticker,
                            news_signal=news,
                            tech_recommendation=tech,
                            buy_considered=1,
                            decision="rejected",
                            rejection_reason="tech_veto",
                            composite_score=preview.composite_score,
                        )
                    continue

                regime_ok, regime_reason = tech_passes_regime(tech, regime)
                if not regime_ok:
                    if self.ledger:
                        self.ledger.save_scan_result(
                            ticker=ticker,
                            news_signal=news,
                            tech_recommendation=tech,
                            buy_considered=1,
                            decision="rejected",
                            rejection_reason="regime_gate",
                            composite_score=preview.composite_score,
                        )
                    continue

                score = float(tech.get("technical_score", 0) or 0)
                min_with_news = effective_min_buy_score(
                    config.MIN_BUY_SCORE_WITH_NEWS, regime
                )
                min_tech_only = effective_min_buy_score(
                    config.MIN_BUY_SCORE_FOR_TECH_ONLY, regime
                )
                if is_positive_news(news) and score < min_with_news:
                    if not (
                        config.ENABLE_TECHNICAL_ONLY_BUYS
                        and score >= min_tech_only
                    ):
                        continue
                elif score < min_tech_only:
                    continue

                rec_cash = float(tech.get("recommended_cash_rub") or intended_cash)
                candidates.append(
                    TradeCandidate(
                        decision_id=TradeCandidate.new_id(),
                        action="BUY",
                        ticker=ticker,
                        quantity=0,
                        cash_rub=rec_cash,
                        confidence=min(
                            float(news.get("confidence", 0) or 0),
                            float(tech.get("confidence", 0)),
                        ),
                        priority_score=deterministic_priority(news, tech),
                        reasoning=news_reason,
                        news_payload=news,
                        tech_payload=tech,
                    )
                )
                buys_today += 1

        buy_only = [c for c in candidates if c.action == "BUY"]
        sell_only = [c for c in candidates if c.action == "SELL"]

        if config.ENABLE_PORTFOLIO_ROTATION and buy_only and sell_only:
            from orchestration.schemas import ExitCandidate

            exit_objs = [
                ExitCandidate(
                    ticker=c.ticker,
                    quantity=c.quantity,
                    priority_score=c.priority_score,
                    recommended_action=c.tech_payload.get(
                        "recommended_action", "EXIT_POSITION"
                    ),
                    tech_payload=c.tech_payload,
                    news_payload=c.news_payload,
                    reasoning=c.reasoning,
                )
                for c in sell_only
            ]
            rot = self.rotation.build_rotation_plan(
                exit_objs, buy_only, portfolio_state, positions, prices
            )
            if rot:
                log.info(f"Portfolio rotation: {len(rot)} planned trades")
                rot_ids = {(d.ticker, d.action) for d in rot}
                candidates = [
                    c for c in candidates if (c.ticker, c.action) not in rot_ids
                ]
                for d in rot:
                    candidates.append(
                        TradeCandidate(
                            decision_id=d.decision_id,
                            action=d.action,
                            ticker=d.ticker,
                            quantity=d.quantity,
                            cash_rub=d.cash_rub,
                            confidence=d.confidence,
                            priority_score=1.0,
                            reasoning=d.reasoning,
                            news_payload=d.news_payload,
                            tech_payload=d.tech_payload,
                            final_reason=d.final_reason,
                        )
                    )

        approved, rejected = self.apply_hard_filters(candidates, portfolio_state)

        approved.sort(
            key=lambda c: (
                0 if c.action == "SELL" and c.tech_payload.get("exit_urgency") == "HIGH" else 1,
                -c.priority_score,
            )
        )
        approved = approved[: config.MAX_TRADES_PER_CYCLE]
        if self.trace:
            self.trace.say(
                "orchestrator",
                f"Итог цикла: approved={len(approved)}, rejected={len(rejected)}.",
                event_type="cycle_end",
            )
        return approved, rejected

    def build_candidates(
        self,
        portfolio_state: dict,
        news_signals: dict[str, dict] | list[dict],
        prices: dict[str, float],
        risk_alerts: list[dict] | None = None,
        tech_recommendations: dict[str, dict] | None = None,
        in_session: bool = True,
    ) -> list[TradeCandidate]:
        tech_recs = tech_recommendations if tech_recommendations is not None else self.tech.get_recommendations()
        approved, _rejected = self.build_cycle_decisions(
            portfolio_state,
            news_signals,
            tech_recs,
            prices,
            risk_alerts,
            in_session=in_session,
        )
        return approved

    def apply_hard_filters(
        self,
        candidates: list[TradeCandidate],
        portfolio_state: dict,
    ) -> tuple[list[TradeCandidate], list[TradeCandidate]]:
        approved: list[TradeCandidate] = []
        rejected: list[TradeCandidate] = []

        for c in candidates:
            if c.action == "BUY":
                window_ok, window_reason = entry_window_allows()
                if not window_ok:
                    c.status = "rejected"
                    c.final_reason = window_reason
                    rejected.append(c)
                    continue
                cd = self.cooldown.allow_buy(c.ticker)
                if not cd.allowed:
                    c.status = "rejected"
                    c.final_reason = cd.reason
                    rejected.append(c)
                    continue
                rd = self.risk.evaluate_buy(c, portfolio_state)
            else:
                cd = self.cooldown.allow_sell(c.ticker)
                if not cd.allowed:
                    c.status = "rejected"
                    c.final_reason = cd.reason
                    rejected.append(c)
                    continue
                rd = self.risk.evaluate_sell(c, portfolio_state)

            c.risk_payload = {
                "allowed": rd.allowed,
                "reason": rd.reason,
                "adjusted_quantity": rd.adjusted_quantity,
            }
            if not rd.allowed:
                c.status = "rejected"
                c.final_reason = rd.reason
                rejected.append(c)
                if self.trace:
                    self.trace.risk_block(c.ticker, c.action, rd.reason)
                continue

            c.quantity = rd.adjusted_quantity
            if c.action == "BUY":
                c.cash_rub = rd.adjusted_cash_rub
            c.status = "approved"
            c.final_reason = rd.reason
            approved.append(c)

        approved.sort(key=lambda x: x.priority_score, reverse=True)
        return approved, rejected

    def to_trade_decisions(
        self, candidates: list[TradeCandidate], max_count: int | None = None
    ):
        from orchestration.schemas import TradeDecision

        limit = max_count or config.MAX_TRADES_PER_CYCLE
        out: list[TradeDecision] = []
        for c in candidates[:limit]:
            if c.action == "HOLD":
                continue
            out.append(
                TradeDecision(
                    decision_id=c.decision_id,
                    action=c.action,
                    ticker=c.ticker,
                    quantity=c.quantity,
                    cash_rub=c.cash_rub,
                    confidence=c.confidence,
                    reasoning=c.reasoning,
                    news_payload=c.news_payload,
                    tech_payload=c.tech_payload,
                    risk_payload=c.risk_payload,
                    final_reason=c.final_reason,
                    status=c.status,
                )
            )
        return out
