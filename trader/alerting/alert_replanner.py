"""Periodic alert plan rebuild."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import config
from agents.ticker_dossier import TickerDossierBuilder, compute_risk_envelope
from alerting.alert_planner_agent import AlertPlannerAgent
from alerting.store import AlertStore
from alerting.validators import plan_to_immediate_wake
from alerting.wake_event_bus import WakeEventBus
from arena_client import ArenaGoClient
from clients.tech_advisor_client import TechAdvisorClient
from clients.telegram_news_client import TelegramNewsClient
from logger_setup import log
from market_data import MarketDataProvider
from orchestration.agentic_decision_engine import AgenticDecisionEngine
from portfolio_state import build_portfolio_state, portfolio_state_from_arena

MSK = timezone(timedelta(hours=3))


class AlertReplanner:
    def __init__(
        self,
        store: AlertStore | None = None,
        bus: WakeEventBus | None = None,
        planner: AlertPlannerAgent | None = None,
        dossier_builder: TickerDossierBuilder | None = None,
        tech: TechAdvisorClient | None = None,
        news: TelegramNewsClient | None = None,
        market: MarketDataProvider | None = None,
        arena: ArenaGoClient | None = None,
    ):
        self.store = store or AlertStore()
        self.bus = bus or WakeEventBus()
        self.planner = planner or AlertPlannerAgent()
        self.dossier_builder = dossier_builder or TickerDossierBuilder()
        self.tech = tech or TechAdvisorClient(config.TECH_ADVISOR_BASE_URL)
        self.news = news or TelegramNewsClient(config.TELEGRAM_NEWS_BASE_URL)
        self.market = market or MarketDataProvider()
        self.arena = arena or ArenaGoClient()
        self._last_replan: datetime | None = None

    def replan_interval_minutes(self, market_context: dict | None = None) -> int:
        from datetime import datetime, timezone, timedelta

        MSK = timezone(timedelta(hours=3))
        now = datetime.now(MSK)
        from schedule.market_schedule import is_agent_trading_allowed

        in_session = is_agent_trading_allowed(now)
        if not in_session:
            return config.ALERT_REPLAN_SLOW_INTERVAL_MINUTES
        if market_context and float(market_context.get("hi2_elevated_tickers") or 0) >= 5:
            return config.ALERT_REPLAN_FAST_INTERVAL_MINUTES
        return config.ALERT_REPLAN_INTERVAL_MINUTES

    def replan_due(self, market_context: dict | None = None) -> bool:
        interval = self.replan_interval_minutes(market_context)
        if self._last_replan is None:
            ts = self.store.get_last_replan_ts()
            if ts:
                try:
                    self._last_replan = datetime.fromisoformat(ts)
                except Exception:
                    pass
        if self._last_replan is None:
            return True
        elapsed = (datetime.now(MSK) - self._last_replan.astimezone(MSK)).total_seconds()
        return elapsed >= interval * 60

    async def replan_tickers(
        self,
        secids: list[str] | None = None,
        *,
        portfolio_state: dict | None = None,
        market_context: dict | None = None,
    ) -> int:
        if not config.ENABLE_ALERT_PLANNER:
            return 0
        expired = self.store.expire_stale_alerts()
        if expired:
            log.info(f"Expired {expired} stale alerts")

        universe = secids or list(config.TICKERS)
        ps = portfolio_state or self._default_portfolio_state()
        risk = compute_risk_envelope(ps)
        mctx = market_context or self.tech.get_market_context()
        tech_recs = self.tech.get_recommendations()
        algopack, news = AgenticDecisionEngine.collect_snapshots(
            self.tech, self.news, universe
        )
        prices = self.market.get_all_prices()
        md = {s: prices.get(s, {}) for s in universe}
        recent_trades: list[dict] = []

        count = 0
        for secid in universe:
            secid = secid.upper()
            dossier = self.dossier_builder.build_dossier(
                secid=secid,
                portfolio_state=ps,
                algopack_data=algopack.get(secid, {}),
                tech_features=algopack.get(secid, {}),
                news_signal=news.get(secid),
                recent_news=(news.get(secid) or {}).get("recent_news", []),
                marketdata=md.get(secid, {}),
                recent_bot_trades=recent_trades,
                market_context=mctx,
                tech_recommendation=tech_recs.get(secid),
            )
            prior = self.store.get_sticky_thesis(secid)
            prior_payload = prior.model_dump(mode="json") if prior else None
            plan = await self.planner.plan_alerts_for_ticker_async(
                dossier, ps, risk, prior_sticky_thesis=prior_payload
            )
            immediate = plan_to_immediate_wake(plan)
            if immediate:
                etype, tick, pri, payload = immediate
                self.bus.create_event(etype, secid=tick, priority=pri, payload=payload)
            elif plan.alerts:
                self.store.replace_alerts_for_secid(secid, plan.alerts)
            count += 1

        self._last_replan = datetime.now(MSK)
        self.store.set_last_replan_ts()
        new_epoch = self.store.bump_replan_epoch()
        self.store.expire_mega_before_epoch(max(0, new_epoch - 1))
        log.info(f"Alert replan complete for {count} tickers (epoch={new_epoch})")
        return count

    async def run_forever(self) -> None:
        log.info("AlertReplanner started")
        while True:
            try:
                if config.ENABLE_ALERT_PLANNER:
                    mctx = self.tech.get_market_context()
                    requested = self.store.pop_replan_requests()
                    if requested:
                        log.info(f"Alert replan on demand for {requested}")
                        await self.replan_tickers(requested, market_context=mctx)
                    elif self.replan_due(mctx):
                        await self.replan_tickers(market_context=mctx)
            except Exception as e:
                log.error(f"AlertReplanner error: {e}", exc_info=True)
            interval = self.replan_interval_minutes()
            await asyncio.sleep(max(60, interval * 60 // 2))

    def _default_portfolio_state(self) -> dict[str, Any]:
        prices_data = self.market.get_all_prices()
        prices = {
            secid: data["LAST"]
            for secid, data in prices_data.items()
            if data.get("LAST") is not None
        }
        try:
            return portfolio_state_from_arena(self.arena, prices)
        except Exception as exc:
            log.warning(f"Arena portfolio sync failed, using flat fallback: {exc}")
            return build_portfolio_state({}, float(config.INITIAL_CAPITAL), prices)
