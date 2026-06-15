"""Scan full ticker universe and build BUY shortlist without calling /advice for all."""

from __future__ import annotations

import config
from orchestration.schemas import BuyCandidatePreview
from orchestration.signal_fusion import composite_score, is_negative_news, is_positive_news
from orchestration.staleness import is_news_stale, is_tech_stale
from storage.ledger import Ledger


class UniverseScanner:
    def __init__(self, ledger: Ledger | None = None):
        self.ledger = ledger

    def build_buy_shortlist(
        self,
        universe: list[str],
        news_signals: dict[str, dict],
        tech_recommendations: dict[str, dict],
        portfolio_state: dict,
    ) -> list[BuyCandidatePreview]:
        previews: list[BuyCandidatePreview] = []
        positions = portfolio_state.get("positions", {})
        equity = float(portfolio_state.get("equity_rub", config.INITIAL_CAPITAL) or 0)
        cash = float(portfolio_state.get("cash_rub", 0) or 0)
        min_cash = equity * config.MIN_CASH_PCT
        open_count = sum(
            1 for p in positions.values() if int(p.get("quantity", 0)) > 0
        )

        for ticker in universe:
            ticker = ticker.upper()
            news = news_signals.get(ticker, {})
            tech = tech_recommendations.get(ticker, {})
            tech_score = float(tech.get("technical_score", 0) or 0)
            score = composite_score(news, tech)
            reasons: list[str] = []
            buy_considered = 0
            rejection = ""

            if config.KILL_SWITCH:
                rejection = "kill_switch"
            elif ticker not in config.TICKERS:
                rejection = "not_in_universe"
            elif cash - config.DEFAULT_ORDER_CASH_RUB < min_cash:
                rejection = "insufficient_cash"
            elif open_count >= config.MAX_OPEN_POSITIONS:
                pos = positions.get(ticker, {})
                if int(pos.get("quantity", 0)) <= 0:
                    rejection = "max_open_positions"
            elif is_news_stale(news) and is_positive_news(news):
                rejection = "stale_news"
            elif tech and is_tech_stale(tech) and not tech.get("recommended_action"):
                rejection = "stale_tech"
            else:
                pos = positions.get(ticker, {})
                qty = int(pos.get("quantity", 0))
                price = float(portfolio_state.get("prices", {}).get(ticker, 0) or 0)
                pos_value = qty * (price or float(pos.get("avg_price", 0) or 0))
                if equity > 0 and pos_value >= equity * config.MAX_POSITION_PCT:
                    rejection = "already_max_position"
                elif (
                    is_negative_news(news)
                    and tech_score < config.NEGATIVE_NEWS_TECH_OVERRIDE_SCORE
                ):
                    rejection = "negative_news"
                else:
                    tech_action = (tech.get("recommended_action") or tech.get("action") or "").upper()
                    news_ok = (
                        is_positive_news(news)
                        and float(news.get("confidence", 0)) >= config.MIN_NEWS_CONFIDENCE
                    )
                    tech_only_ok = (
                        config.ENABLE_TECHNICAL_ONLY_BUYS
                        and tech_score >= config.MIN_BUY_SCORE_FOR_TECH_ONLY
                    )
                    tech_buy_ok = (
                        tech_action == "BUY" and tech_score >= config.MIN_BUY_SCORE_WITH_NEWS
                    ) or (
                        config.ENABLE_TECHNICAL_ONLY_BUYS
                        and tech_action in ("BUY", "WAIT")
                        and tech_score >= config.MIN_BUY_SCORE_FOR_TECH_ONLY
                    )

                    if news_ok or tech_only_ok or tech_buy_ok:
                        buy_considered = 1
                        reasons.append("shortlist")
                        if news_ok:
                            reasons.append("positive_news")
                        if tech_only_ok:
                            reasons.append("tech_only")
                        if tech_buy_ok:
                            reasons.append("tech_buy_signal")
                        previews.append(
                            BuyCandidatePreview(
                                ticker=ticker,
                                composite_score=score,
                                news_signal=news,
                                tech_recommendation=tech,
                                reasons=reasons,
                            )
                        )
                    else:
                        rejection = "tech_score_too_low"

            if self.ledger:
                self.ledger.save_scan_result(
                    ticker=ticker,
                    news_signal=news,
                    tech_recommendation=tech,
                    buy_considered=buy_considered,
                    exit_considered=0,
                    composite_score=score,
                    decision="shortlist" if buy_considered else "skip",
                    rejection_reason=rejection,
                )

        previews.sort(key=lambda p: p.composite_score, reverse=True)
        return previews[: config.MAX_BUY_CANDIDATES_PER_SCAN]
