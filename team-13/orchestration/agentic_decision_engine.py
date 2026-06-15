"""Main agentic decision engine — dossier → ticker agents → portfolio → risk."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any

import config
from agents.portfolio_manager_agent import PortfolioManagerAgent, PROMPT_VERSION as PM_PROMPT_VERSION
from agents.ticker_to_intents import ticker_decisions_to_portfolio
from agents.schemas import TickerDossier, ValidatedTradeDecision
from agents.ticker_analyst_agent import TickerAnalystAgent, PROMPT_VERSION as TA_PROMPT_VERSION
from agents.ticker_dossier import (
    TickerDossierBuilder,
    build_market_context_summary,
    build_market_overview,
    compute_risk_envelope,
)
from clients.polza_client import PolzaClient
from clients.tech_advisor_client import TechAdvisorClient
from clients.telegram_news_client import TelegramNewsClient
from logger_setup import log
from orchestration.agent_trace import AgentTrace
from risk.risk_governor import RiskGovernor
from risk.trade_budget import TradeBudget
from agents.agent_hooks import after_portfolio_decision, after_ticker_decision
from alerting.intent_brief import intent_from_ticker_decision
from alerting.store import AlertStore
from entry.price_defer_tracker import PriceDeferTracker
from memory.mutate import record_cycle_end
from orchestration.cash_deployment import enrich_portfolio_with_cash_deployment
from orchestration.force_entry_replan import request_replan_for_ignored_force
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))

_ACTIONABLE = frozenset(
    {"BUY", "ADD", "TRIM", "EXIT", "SHORT", "ADD_SHORT", "COVER", "TRIM_SHORT"}
)


class AgenticDecisionEngine:
    def __init__(
        self,
        tech_client: TechAdvisorClient | None = None,
        news_client: TelegramNewsClient | None = None,
        polza: PolzaClient | None = None,
        risk_governor: RiskGovernor | None = None,
        ledger: Ledger | None = None,
        trace: AgentTrace | None = None,
    ):
        self.tech = tech_client or TechAdvisorClient(config.TECH_ADVISOR_BASE_URL)
        self.news = news_client or TelegramNewsClient(config.TELEGRAM_NEWS_BASE_URL)
        self.polza = polza or PolzaClient()
        self.ledger = ledger or Ledger()
        self.trace = trace
        self.dossier_builder = TickerDossierBuilder()
        self.ticker_agent = TickerAnalystAgent(self.polza)
        self.portfolio_agent = PortfolioManagerAgent(self.polza)

    async def run_cycle_decision(
        self,
        portfolio_state: dict,
        universe: list[str],
        algopack_snapshot: dict[str, dict],
        news_snapshot: dict[str, dict],
        marketdata: dict[str, dict],
        recent_trades: list[dict],
        trade_budget: TradeBudget | None = None,
        market_context: dict | None = None,
        tech_recommendations: dict[str, dict] | None = None,
        wake_payload_by_secid: dict[str, dict] | None = None,
        skip_portfolio_if_no_actionable: bool = False,
        fast_path: bool = False,
    ) -> list[ValidatedTradeDecision]:
        cycle_id = self.ledger.start_agent_cycle(portfolio_state)
        mctx_summary = build_market_context_summary(market_context)
        tech_recs = tech_recommendations or {}
        from storage.commission_tracker import CommissionTracker

        equity = float(portfolio_state.get("equity_rub", config.INITIAL_CAPITAL) or 0)
        commission_ctx = CommissionTracker(self.ledger).commission_snapshot(equity)
        portfolio_state["_commission_context"] = commission_ctx

        daily_ctx = {
            "trades_today": trade_budget.trades_today if trade_budget else 0,
            "remaining_hard": trade_budget.remaining_hard if trade_budget else config.HARD_DAILY_TRADE_LIMIT,
            "remaining_soft": trade_budget.remaining_soft if trade_budget else config.SOFT_DAILY_TRADE_LIMIT,
            "soft_limit": config.SOFT_DAILY_TRADE_LIMIT,
            "hard_limit": config.HARD_DAILY_TRADE_LIMIT,
            **commission_ctx,
        }
        risk_envelope = compute_risk_envelope(portfolio_state, trade_budget)

        wake_payloads = wake_payload_by_secid or {}
        tickers: list[TickerDossier] = []
        for secid in universe:
            secid = secid.upper()
            features = algopack_snapshot.get(secid, {})
            news_signal = news_snapshot.get(secid)
            recent_news = news_signal.get("recent_news", []) if news_signal else []
            if not recent_news:
                recent_news = self.news.get_recent_news(secid, hours=config.NEWS_LOOKBACK_HOURS)
            md = marketdata.get(secid, {})
            dossier = self.dossier_builder.build_dossier(
                secid=secid,
                portfolio_state=portfolio_state,
                algopack_data=features,
                tech_features=features,
                news_signal=news_signal,
                recent_news=recent_news,
                marketdata=md,
                recent_bot_trades=recent_trades,
                market_context=market_context,
                tech_recommendation=tech_recs.get(secid),
                wake_payload=wake_payloads.get(secid),
            )
            tickers.append(dossier)

        session = self.dossier_builder.build_market_session_dossier(
            tickers=tickers,
            portfolio_state=portfolio_state,
            risk_envelope=risk_envelope,
            daily_trade_context=daily_ctx,
            market_overview=self._market_overview(tickers, market_context),
            market_context=market_context or {},
        )

        ticker_results = await self.ticker_agent.analyze_batch(
            tickers, risk_envelope, mctx_summary
        )
        ticker_decisions = []
        for dossier, (decision, raw, vstatus) in zip(tickers, ticker_results):
            self.ledger.save_ticker_agent_decision(
                cycle_id=cycle_id,
                secid=dossier.secid,
                dossier_json=dossier.model_dump(mode="json"),
                agent_decision_json=decision.model_dump(mode="json"),
                validation_status=vstatus,
                raw_llm_output=raw,
                prompt_version=TA_PROMPT_VERSION,
                model=config.TICKER_ANALYST_MODEL,
            )
            brief = intent_from_ticker_decision(decision, cycle_id=cycle_id)
            AlertStore(self.ledger.db_path).upsert_sticky_thesis(
                dossier.secid, brief, cycle_id=cycle_id
            )
            ticker_decisions.append(decision)
            if self.trace:
                self.trace.say(
                    "ticker_analyst",
                    f"{decision.secid}: {decision.action} — {decision.thesis[:80]}",
                    ticker=decision.secid,
                    event_type="ticker_decision",
                )
            after_ticker_decision(decision, cycle_id=cycle_id)

        has_actionable = any(d.action in _ACTIONABLE for d in ticker_decisions)
        actionable_count = sum(1 for d in ticker_decisions if d.action in _ACTIONABLE)
        open_needs_review = any(
            int(dossier.current_position.get("quantity", 0) or 0) > 0
            and d.action in ("TRIM", "EXIT", "COVER", "TRIM_SHORT")
            for dossier, (d, _, _) in zip(tickers, ticker_results)
        )
        use_fast_path = (
            fast_path
            or (
                (config.AGGRESSIVE_FAST_PATH or config.ALLOW_FAST_PATH_FOR_HIGH_URGENCY)
                and portfolio_state.get("_wake_priority") in ("HIGH", "CRITICAL")
                and actionable_count <= config.FAST_PATH_MAX_TICKERS
            )
        )
        skip_pm = use_fast_path or (
            skip_portfolio_if_no_actionable
            and not has_actionable
            and not open_needs_review
        )
        if use_fast_path and has_actionable:
            portfolio_decision = ticker_decisions_to_portfolio(
                ticker_decisions,
                portfolio_state,
                comment="Fast path (HIGH urgency) — PM skipped",
            )
            pm_raw, pm_status = "", "fast_path"
        elif skip_pm:
            from agents.schemas import PortfolioAgentDecision

            portfolio_decision = PortfolioAgentDecision(
                portfolio_comment="Cascade skip — no actionable ticker opinions"
            )
            pm_raw, pm_status = "", "skipped"
        else:
            portfolio_decision, pm_raw, pm_status = self.portfolio_agent.decide(
                session, ticker_decisions
            )
        portfolio_decision = enrich_portfolio_with_cash_deployment(
            portfolio_decision, session, ticker_decisions
        )
        after_portfolio_decision(
            portfolio_decision.next_wake_policy,
            portfolio_state=portfolio_state,
        )
        self.ledger.save_portfolio_agent_decision(
            cycle_id=cycle_id,
            raw_decision_json=portfolio_decision.model_dump(mode="json"),
            validated_decision_json=portfolio_decision.model_dump(mode="json"),
            validation_status=pm_status,
            raw_llm_output=pm_raw,
        )

        if self.trace:
            self.trace.say(
                "portfolio_manager",
                portfolio_decision.portfolio_comment[:200],
                event_type="portfolio_decision",
            )

        validated: list[ValidatedTradeDecision] = []
        dossier_by_secid = {d.secid: d for d in tickers}

        for intent in portfolio_decision.decisions:
            dossier = dossier_by_secid.get(intent.secid.upper())
            dq = dossier.data_quality if dossier else None
            ps = dict(portfolio_state)
            if market_context and market_context.get("giga_momentum"):
                ps["_giga_momentum"] = market_context["giga_momentum"]
            v = self.risk_governor_validate(
                intent,
                ps,
                algopack_stale=dq.algopack_stale if dq else True,
                marketdata_stale=dq.marketdata_stale if dq else True,
                trade_budget=trade_budget,
            )
            self.ledger.save_risk_validation(
                cycle_id=cycle_id,
                intent_id=v.intent_id,
                secid=v.secid,
                action=intent.action,
                original_size_json={
                    "cash_rub": v.original_cash_rub,
                    "quantity": v.original_quantity,
                },
                adjusted_size_json={
                    "cash_rub": v.cash_rub,
                    "quantity": v.quantity,
                },
                status=v.status,
                reason=v.rejection_reason or v.adjustment_reason or "",
            )
            if v.status in ("approved", "adjusted") and v.action != "HOLD":
                validated.append(v)

        validated.sort(
            key=lambda x: (
                0 if x.action == "SELL" else 1,
                {"HIGH": 3, "MEDIUM": 2, "LOW": 1}.get(x.priority, 1),
            ),
            reverse=False,
        )
        sell_count = sum(1 for v in validated if v.action == "SELL")
        buy_slots = max(0, config.MAX_TRADES_PER_CYCLE - sell_count)
        sells = [v for v in validated if v.action == "SELL"]
        buys = [v for v in validated if v.action == "BUY"][:buy_slots]
        final = (sells + buys)[: config.MAX_TRADES_PER_CYCLE]

        self.ledger.finish_agent_cycle(
            cycle_id=cycle_id,
            market_session_dossier_json=session.model_dump(mode="json"),
            final_decisions_json=[d.model_dump(mode="json") for d in final],
        )

        traded_secids = {v.secid.upper() for v in final}
        record_cycle_end(
            cycle_id=cycle_id,
            ticker_decisions=ticker_decisions,
            traded_secids=traded_secids,
            validated_trades=final,
            wake_payload_by_secid=wake_payloads,
        )
        defer_tracker = PriceDeferTracker(self.ledger)
        for decision in ticker_decisions:
            dossier = dossier_by_secid.get(decision.secid.upper())
            qty = 0
            if dossier:
                qty = int(dossier.current_position.get("quantity", 0) or 0)
            ctx = defer_tracker.build_context(decision.secid, sticky=None)
            if ctx.force_entry_required and decision.action in ("WATCH", "HOLD") and qty == 0:
                log.warning(
                    f"price_defer_force_ignored {decision.secid} "
                    f"action={decision.action} defer_count={ctx.defer_count}"
                )
        request_replan_for_ignored_force(ticker_decisions, portfolio_decision)

        log.info(f"Agentic cycle {cycle_id}: {len(final)} validated trade(s)")
        return final

    def risk_governor_validate(
        self,
        intent,
        portfolio_state: dict,
        *,
        algopack_stale: bool,
        marketdata_stale: bool,
        trade_budget: TradeBudget | None,
    ) -> ValidatedTradeDecision:
        gov = RiskGovernor(trade_budget)
        return gov.validate_trade_intent(
            intent,
            portfolio_state,
            algopack_stale=algopack_stale,
            marketdata_stale=marketdata_stale,
        )

    def run_cycle_decision_sync(self, **kwargs) -> list[ValidatedTradeDecision]:
        return asyncio.run(self.run_cycle_decision(**kwargs))

    def _market_overview(self, tickers: list[TickerDossier], market_context: dict | None) -> str:
        base = build_market_overview(tickers)
        if not market_context:
            return base
        ctx = (
            f"Regime={market_context.get('regime_label', '?')}; "
            f"allow_new_longs={market_context.get('regime_allow_new_longs')}; "
            f"session_open={market_context.get('session_open')}; "
            f"is_trading_day={market_context.get('is_trading_day')}; "
            f"breadth_below_vwap={market_context.get('breadth_below_vwap')}; "
            f"universe_avg_return={market_context.get('universe_avg_return_pct')}%; "
            f"hi2_elevated={market_context.get('hi2_elevated_tickers')}"
        )
        return f"{base}. Market: {ctx}"

    @staticmethod
    def collect_snapshots(
        tech_client: TechAdvisorClient,
        news_client: TelegramNewsClient,
        universe: list[str],
        hours: int | None = None,
    ) -> tuple[dict[str, dict], dict[str, dict]]:
        hours = hours or config.NEWS_LOOKBACK_HOURS
        algopack = tech_client.get_features_batch(universe)
        news_signals = news_client.get_all_signals(hours=hours)
        enriched: dict[str, dict] = {}
        for secid in universe:
            sig = news_signals.get(secid.upper(), {})
            sig = dict(sig)
            sig["recent_news"] = news_client.get_recent_news(secid, hours=hours)
            enriched[secid.upper()] = sig
        return algopack, enriched

    async def run_targeted_cycle(
        self,
        portfolio_state: dict,
        trigger_tickers: list[str],
        wake_events: list[Any] | None = None,
        marketdata: dict[str, dict] | None = None,
        trade_budget: TradeBudget | None = None,
        market_context: dict | None = None,
        tech_recommendations: dict[str, dict] | None = None,
        recent_trades: list[dict] | None = None,
        wake_payload_by_secid: dict[str, dict] | None = None,
        skip_portfolio_if_no_actionable: bool = False,
        fast_path: bool = False,
    ) -> list[ValidatedTradeDecision]:
        """Run agentic pipeline for triggered tickers + open positions."""
        open_positions = [
            s.upper()
            for s, p in portfolio_state.get("positions", {}).items()
            if int(p.get("quantity", 0) or 0) > 0
        ]
        universe = sorted(set(t.upper() for t in trigger_tickers) | set(open_positions))
        if not universe:
            universe = list(config.TICKERS)

        if self.trace and wake_events:
            for ev in wake_events:
                self.trace.say(
                    "wake_event",
                    f"{ev.event_type} {ev.secid or ''} — {ev.payload_json.get('reason', '')[:60]}",
                    ticker=ev.secid,
                    event_type="wake_event",
                    payload={"wake_event_id": ev.id, **(ev.payload_json or {})},
                )

        algopack, news = self.collect_snapshots(self.tech, self.news, universe)
        md = marketdata or {}
        wake_map = wake_payload_by_secid or self._wake_payload_by_secid(wake_events)
        max_prio = "NORMAL"
        for ev in wake_events or []:
            p = str(getattr(ev, "priority", "NORMAL") or "NORMAL").upper()
            if p == "CRITICAL":
                max_prio = "CRITICAL"
                break
            if p == "HIGH" and max_prio != "CRITICAL":
                max_prio = "HIGH"
        portfolio_state = {
            **portfolio_state,
            "_wake_priority": max_prio,
            "_wake_confirmed": max_prio in ("HIGH", "CRITICAL"),
        }
        return await self.run_cycle_decision(
            portfolio_state=portfolio_state,
            universe=universe,
            algopack_snapshot=algopack,
            news_snapshot=news,
            marketdata=md,
            recent_trades=recent_trades or [],
            trade_budget=trade_budget,
            market_context=market_context,
            tech_recommendations=tech_recommendations,
            wake_payload_by_secid=wake_map,
            skip_portfolio_if_no_actionable=skip_portfolio_if_no_actionable,
            fast_path=max_prio in ("HIGH", "CRITICAL")
            and (config.AGGRESSIVE_FAST_PATH or config.ALLOW_FAST_PATH_FOR_HIGH_URGENCY),
        )

    @staticmethod
    def _wake_payload_by_secid(wake_events: list[Any] | None) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for ev in wake_events or []:
            secid = str(getattr(ev, "secid", None) or "").upper()
            if not secid:
                continue
            payload = dict(getattr(ev, "payload_json", None) or {})
            payload.setdefault("event_type", getattr(ev, "event_type", None))
            if secid not in out:
                out[secid] = payload
                continue
            existing = list(out[secid].get("accumulated_mega_alerts") or [])
            new_items = list(payload.get("accumulated_mega_alerts") or [])
            out[secid]["accumulated_mega_alerts"] = existing + new_items
            if payload.get("replan_epoch") is not None:
                out[secid]["replan_epoch"] = payload["replan_epoch"]
            if payload.get("alert_intent") and not out[secid].get("alert_intent"):
                out[secid]["alert_intent"] = payload["alert_intent"]
            if payload.get("sticky_thesis") and not out[secid].get("sticky_thesis"):
                out[secid]["sticky_thesis"] = payload["sticky_thesis"]
            if payload.get("alert_type"):
                out[secid]["alert_type"] = payload["alert_type"]
            if payload.get("reason"):
                out[secid]["reason"] = payload["reason"]
        return out
