"""
MoexTrade AI — Main Orchestrator
Risk-governed trading loop with Telegram news + ALGOPACK tech advisor.
LLM ranks only pre-approved candidates.
"""

import os
import signal
import sys
import time

if sys.platform == "win32":
    os.environ["PYTHONIOENCODING"] = "utf-8"
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

import asyncio
from datetime import datetime, timezone, timedelta

import config
from alerting.wake_event_bus import WakeEventBus
from analytics import Analytics
from arena_client import ArenaGoClient
from clients.telegram_news_client import TelegramNewsClient
from clients.tech_advisor_client import TechAdvisorClient
from execution.execution_gateway import ExecutionGateway
from logger_setup import log
from market_data import MarketDataProvider
from orchestration.agent_trace import AgentTrace
from agents.market_regime_agent import MarketRegimeAgent
from agents.position_guardian_agent import PositionGuardianAgent
from orchestration.agentic_decision_engine import AgenticDecisionEngine
from orchestration.cascade_runner import CascadeRunner
from orchestration.decision_engine import DecisionEngine
from scheduling.agent_scheduler import AgentScheduler
from storage.agent_tables import AgentTables
from thesis.conviction_decay import ConvictionDecay
from thesis.thesis_guard import ThesisGuard
from orchestration.llm_ranker import LLMRanker
from portfolio import PortfolioTracker
from portfolio_state import build_portfolio_state
from risk.cooldown import CooldownManager
from risk.entry_gates import entry_window_allows
from risk.risk_governor import RiskGovernor
from schedule.market_schedule import (
    is_agent_trading_allowed,
    is_trader_operational,
    is_trading_time,
    session_status,
    time_until_trading,
)
from risk.trade_budget import TradeBudget
from risk_manager import RiskManager
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


def _count_arena_trades_today(arena: ArenaGoClient) -> int:
    today = datetime.now(MSK).strftime("%Y-%m-%d")
    trades = arena.get_trades()
    count = 0
    for t in trades:
        ts = t.get("timestamp") or t.get("created_at") or ""
        if str(ts).startswith(today):
            count += 1
    return count


def _build_portfolio_state(
    portfolio: PortfolioTracker, prices: dict[str, float]
) -> dict:
    return build_portfolio_state(portfolio.positions, portfolio.cash_balance or 0.0, prices)


class MoexTradeBot:
    """Main trading orchestrator."""

    def __init__(self):
        log.info("=" * 50)
        log.info("  MoexTrade AI Orchestrator — Starting...")
        log.info("=" * 50)

        self.ledger = Ledger()
        self.market = MarketDataProvider()
        self.news_client = TelegramNewsClient(config.TELEGRAM_NEWS_BASE_URL)
        self.tech_client = TechAdvisorClient(config.TECH_ADVISOR_BASE_URL)
        self.arena = ArenaGoClient()
        self.portfolio = PortfolioTracker()
        self.analytics = Analytics(self.portfolio)
        self.legacy_risk = RiskManager()
        self.execution = ExecutionGateway(self.arena, self.ledger)
        self.llm_ranker = LLMRanker(ledger=self.ledger)
        self.wake_bus = WakeEventBus()
        self._last_scheduled_review: datetime | None = None
        self._scheduler = AgentScheduler(wake_bus=self.wake_bus)
        self._agent_tables = AgentTables()
        self._regime_agent = MarketRegimeAgent()
        self._guardian_agent = PositionGuardianAgent()
        self._thesis_guard = ThesisGuard(wake_bus=self.wake_bus)
        self._conviction_decay = ConvictionDecay()
        self._last_regime_review: datetime | None = None

        self._running = True
        self._cycle_count = 0

        if config.DRY_RUN:
            log.info("DRY_RUN=true — orders will NOT be sent to ArenaGo")
        if config.KILL_SWITCH:
            log.warning("KILL_SWITCH=true — new buys and shorts blocked")
        if config.ENABLE_SHORT_TRADING:
            log.info("ENABLE_SHORT_TRADING=true — short opens allowed when risk approves")
        if config.ENABLE_AGENTIC_DECISIONS:
            log.info("ENABLE_AGENTIC_DECISIONS=true — agent-driven decision mode")
        if config.ENABLE_EVENT_DRIVEN_TRADING:
            log.info("ENABLE_EVENT_DRIVEN_TRADING=true — event-driven wake loop")
        if config.ENABLE_AGENT_SCHEDULER:
            log.info("ENABLE_AGENT_SCHEDULER=true — agent-driven sleep scheduling")

    def stop(self):
        self._running = False
        log.info("Shutdown signal received")

    def initialize(self):
        log.info("Initializing...")
        bots = self.arena.get_bots()
        if bots:
            log.info(f"Connected to ArenaGo. Found {len(bots)} bot(s)")
        cash = self.arena.get_cash_balance()
        positions = self.arena.get_positions()
        self.portfolio.sync_from_arena(positions, cash)
        if cash is None:
            self.portfolio.cash_balance = config.INITIAL_CAPITAL

        tg_h = self.news_client.health()
        tech_h = self.tech_client.health()
        self.ledger.save_service_health("telegram_news", tg_h.get("status") == "ok", tg_h)
        self.ledger.save_service_health(
            "tech_advisor", tech_h.get("status") not in ("error",), tech_h
        )
        log.info(f"Telegram news: {tg_h.get('status', 'unknown')}")
        log.info(f"Tech advisor: {tech_h.get('status', 'unknown')}")
        if config.ENABLE_MARKET_REGIME_AGENT:
            regime = self._regime_agent.assess()
            self._last_regime_review = datetime.now(MSK)
            log.info(f"Market regime: {regime.regime} ({regime.confidence:.2f})")
        log.info("Initialization complete")

    def run_cycle(
        self,
        *,
        wake_events: list | None = None,
        trigger_tickers: list[str] | None = None,
        scheduled_review: bool = False,
    ):
        self._cycle_count += 1
        mode = "scheduled" if scheduled_review else ("wake" if wake_events else "polling")
        log.info(f"\n{'─' * 40}")
        log.info(
            f"Cycle #{self._cycle_count} ({mode}) — "
            f"{datetime.now(MSK).strftime('%H:%M:%S MSK')}"
        )
        if wake_events:
            log.info(f"Wake events: {len(wake_events)}")
        if trigger_tickers:
            log.info(f"Target tickers: {', '.join(trigger_tickers[:10])}")
        log.info(f"{'─' * 40}")

        cycle_id = datetime.now(MSK).strftime("%Y-%m-%d %H:%M:%S")
        trace = AgentTrace(self.ledger, cycle_id=cycle_id)
        in_session = is_agent_trading_allowed()

        # 1. Sync portfolio
        cash = self.arena.get_cash_balance()
        positions_raw = self.arena.get_positions()
        self.portfolio.sync_from_arena(positions_raw, cash)

        # 2. Prices (batch ISS; wake cycles only need trigger + open positions)
        price_secids: set[str] = {s.upper() for s in config.TICKERS}
        if trigger_tickers:
            price_secids.update(s.upper() for s in trigger_tickers)
        price_secids.update(self.portfolio.positions.keys())
        prices_data = self.market.get_all_prices(price_secids)
        if not prices_data:
            log.warning("No price data — skipping cycle")
            return
        current_prices = {
            secid: data["LAST"]
            for secid, data in prices_data.items()
            if data.get("LAST") is not None
        }
        portfolio_state = _build_portfolio_state(self.portfolio, current_prices)
        entry_ok, entry_reason = entry_window_allows()
        portfolio_state["_allow_buys"] = in_session and not config.KILL_SWITCH and entry_ok
        portfolio_state["_allow_shorts"] = (
            config.ENABLE_SHORT_TRADING
            and in_session
            and not config.KILL_SWITCH
            and entry_ok
        )
        portfolio_state["_entry_window_reason"] = entry_reason

        # 3. Telegram news + tech recommendations
        log.info("Fetching Telegram news signals...")
        news_signals = self.news_client.get_all_signals(hours=config.NEWS_LOOKBACK_HOURS)
        log.info(f"Got {len(news_signals)} ticker news aggregates")
        trace.news_summary(
            news_signals if isinstance(news_signals, dict) else {}
        )

        log.info("Fetching tech recommendations...")
        tech_recommendations = self.tech_client.get_recommendations()
        log.info(f"Got {len(tech_recommendations)} tech recommendations")
        trace.tech_summary(tech_recommendations)

        # 4. Risk alerts (fallback exits)
        risk_alerts = self.legacy_risk.check_position_alerts(
            self.portfolio.positions, current_prices
        )

        # 5. Trade budget
        arena_trades_today = _count_arena_trades_today(self.arena)
        trade_budget = TradeBudget(arena_trades_today, self.ledger)
        log.info(f"Trade budget: {trade_budget.summary()}")

        cooldown = CooldownManager(self.ledger)
        risk_governor = RiskGovernor(trade_budget)

        if (
            not config.ENABLE_AGENTIC_DECISIONS
            and config.DISABLE_LEGACY_DECISION_ENGINE
        ):
            log.error(
                "DISABLE_LEGACY_DECISION_ENGINE=true requires ENABLE_AGENTIC_DECISIONS=true"
            )
            return

        if config.ENABLE_MARKET_REGIME_AGENT:
            if self._regime_agent.regime_review_due(self._last_regime_review):
                regime = self._regime_agent.assess(market_context=None)
                self._last_regime_review = datetime.now(MSK)
                portfolio_state["_regime_favor_longs"] = regime.implications.favor_longs
                portfolio_state["_regime_favor_shorts"] = (
                    regime.implications.favor_shorts and config.ENABLE_SHORT_TRADING
                )
                portfolio_state["_regime_label"] = regime.regime

        if config.ENABLE_AGENTIC_DECISIONS:
            universe = trigger_tickers or config.TICKERS
            algopack, news_enriched = AgenticDecisionEngine.collect_snapshots(
                self.tech_client,
                self.news_client,
                universe if trigger_tickers else config.TICKERS,
            )
            md_by_ticker = {
                t: prices_data.get(t, {}) for t in config.TICKERS if t in prices_data
            }
            recent_trades = self.ledger.recent_orders(limit=50)
            agentic = AgenticDecisionEngine(
                tech_client=self.tech_client,
                news_client=self.news_client,
                ledger=self.ledger,
                trace=trace,
            )
            market_ctx = self.tech_client.get_market_context()
            if (
                config.ENABLE_CASCADE_WAKE_HANDLING
                and (trigger_tickers or wake_events)
            ):
                cascade = CascadeRunner(agentic)
                validated = asyncio.run(
                    cascade.run_wake_cycle(
                        portfolio_state=portfolio_state,
                        trigger_tickers=universe,
                        wake_payload_by_secid=AgenticDecisionEngine._wake_payload_by_secid(
                            wake_events
                        ),
                        trade_budget=trade_budget,
                        market_context=market_ctx,
                    )
                )
            elif trigger_tickers or wake_events:
                validated = asyncio.run(
                    agentic.run_targeted_cycle(
                        portfolio_state=portfolio_state,
                        trigger_tickers=universe,
                        wake_events=wake_events or [],
                        marketdata=md_by_ticker,
                        trade_budget=trade_budget,
                        market_context=market_ctx,
                        tech_recommendations=tech_recommendations,
                        recent_trades=recent_trades,
                        skip_portfolio_if_no_actionable=(
                            config.SKIP_PORTFOLIO_MANAGER_IF_NO_ACTIONABLE
                            and config.ENABLE_CASCADE_WAKE_HANDLING
                        ),
                    )
                )
            else:
                validated = asyncio.run(
                    agentic.run_cycle_decision(
                        portfolio_state=portfolio_state,
                        universe=config.TICKERS,
                        algopack_snapshot=algopack,
                        news_snapshot=news_enriched,
                        marketdata=md_by_ticker,
                        recent_trades=recent_trades,
                        trade_budget=trade_budget,
                        market_context=market_ctx,
                        tech_recommendations=tech_recommendations,
                    )
                )
            decisions = ExecutionGateway.from_validated(validated, current_prices)
            log.info(f"Agentic validated decisions: {len(decisions)}")
            if config.ENABLE_POSITION_GUARDIAN:
                from agents.ticker_dossier import compute_risk_envelope

                risk_env = compute_risk_envelope(portfolio_state, trade_budget)
                self._guardian_agent.sync_guardians(
                    self.portfolio.positions,
                    portfolio_state=portfolio_state,
                    algopack=algopack,
                    news=news_enriched,
                    marketdata=md_by_ticker,
                    risk_envelope=risk_env,
                    recent_bot_trades=recent_trades,
                )
        elif not config.DISABLE_LEGACY_DECISION_ENGINE:
            engine = DecisionEngine(
                self.tech_client,
                risk_governor,
                cooldown,
                trade_budget,
                ledger=self.ledger,
                trace=trace,
            )

            # 6. Universe scan + position review + decisions
            if not in_session:
                log.info("Outside session — new buys blocked")
            approved, rejected = engine.build_cycle_decisions(
                portfolio_state,
                news_signals,
                tech_recommendations,
                current_prices,
                risk_alerts,
                in_session=in_session and not config.KILL_SWITCH,
            )
            for r in rejected:
                self.ledger.save_decision(
                    decision_id=r.decision_id,
                    ticker=r.ticker,
                    action=r.action,
                    quantity=r.quantity,
                    cash_rub=r.cash_rub,
                    status="rejected",
                    news_payload=r.news_payload,
                    tech_payload=r.tech_payload,
                    risk_payload=r.risk_payload,
                    final_reason=r.final_reason,
                )
                log.info(f"Rejected {r.action} {r.ticker}: {r.final_reason}")

            log.info(f"Approved candidates: {len(approved)}, rejected: {len(rejected)}")

            # 7. Optional LLM ranking
            max_trades = config.MAX_TRADES_PER_CYCLE
            if trade_budget.remaining_hard <= config.RESERVED_EXIT_TRADES:
                max_trades = min(max_trades, 1)

            decisions = self.llm_ranker.rank(
                approved, portfolio_state, max_trades, trace=trace
            )
        else:
            log.warning("No decision engine enabled — cycle skipped")
            decisions = []

        # 8. Execute
        if decisions:
            for d in decisions:
                trace.say(
                    "execution",
                    f"К исполнению: {d.action} {d.ticker} "
                    f"qty={d.quantity} cash={d.cash_rub:.0f}",
                    ticker=d.ticker,
                    event_type="execute",
                )
            results = self.execution.execute(decisions, current_prices)
            for d, r in zip(decisions, results):
                if not r.get("dry_run") and r.get("success"):
                    self.portfolio.record_trade(
                        r, d.action, d.ticker, d.quantity, d.reasoning
                    )
        else:
            log.info("No trade decisions this cycle")

        # 9. Snapshot & report
        from storage.commission_tracker import CommissionTracker
        from risk.commission_calibration import CommissionCalibration

        equity = float(portfolio_state.get("equity_rub", 0) or 0)
        comm_snap = CommissionTracker(self.ledger).commission_snapshot(equity)
        CommissionCalibration(self.ledger).run_hourly(equity)
        self.ledger.save_portfolio_snapshot(
            portfolio_state["cash_rub"],
            portfolio_state["equity_rub"],
            portfolio_state["positions"],
            daily_commission_paid_rub=comm_snap.get("daily_commission_paid_rub"),
            daily_commission_paid_pct=comm_snap.get("daily_commission_spent_pct"),
        )
        self.portfolio.take_snapshot(current_prices)
        self.analytics.print_report(current_prices)

        if wake_events:
            ids = [e.id for e in wake_events if e.id is not None]
            self.wake_bus.mark_processed(ids)

    def scheduled_review_due(self) -> bool:
        if self._last_scheduled_review is None:
            return True
        elapsed = (datetime.now(MSK) - self._last_scheduled_review).total_seconds()
        return elapsed >= config.SCHEDULED_REVIEW_INTERVAL_MINUTES * 60

    def run_event_driven(self):
        """Wait for wake_events or periodic scheduled review."""
        self.initialize()
        log.info(
            f"Event-driven mode: poll={config.WAKE_EVENT_POLL_INTERVAL_SECONDS}s, "
            f"review={config.SCHEDULED_REVIEW_INTERVAL_MINUTES}min"
        )
        while self._running:
            try:
                active = is_trader_operational()
                if not active:
                    wait_str = time_until_trading()
                    st = session_status()
                    log.info(
                        f"Outside MOEX operational window ({st.session_kind}). "
                        f"Next session ~{wait_str}"
                    )
                    for _ in range(300):
                        if not self._running:
                            break
                        time.sleep(1)
                    continue

                events = self.wake_bus.get_pending_events()
                if events:
                    tickers = sorted(
                        {e.secid.upper() for e in events if e.secid}
                    )
                    self.run_cycle(wake_events=events, trigger_tickers=tickers)
                elif self.scheduled_review_due():
                    self._last_scheduled_review = datetime.now(MSK)
                    self.run_cycle(scheduled_review=True)
                else:
                    pending = self.wake_bus.count_pending()
                    if pending:
                        log.debug(f"Pending wake events: {pending}")
                    for _ in range(config.WAKE_EVENT_POLL_INTERVAL_SECONDS):
                        if not self._running:
                            break
                        time.sleep(1)
            except KeyboardInterrupt:
                self.stop()
            except Exception as e:
                log.error(f"Event loop error: {e}", exc_info=True)
                time.sleep(60)

    def _agent_background_tick(self, prices: dict[str, float] | None = None) -> None:
        prices = prices or {}
        if config.ENABLE_THESIS_GUARD or config.ENABLE_CONVICTION_DECAY:
            try:
                feats = self.tech_client.get_features_batch(list(config.TICKERS), live=True)
                features_by = {
                    s: (v.get("features") or {}) for s, v in feats.items()
                }
            except Exception:
                features_by = {}
            if config.ENABLE_THESIS_GUARD:
                self._thesis_guard.run_checks(
                    features_by_secid=features_by, prices=prices
                )
            for secid in self._conviction_decay.run_tick():
                self.wake_bus.create_event(
                    "SCHEDULED_REVIEW",
                    secid=secid,
                    priority="MEDIUM",
                    payload={"reason": "thesis conviction decay"},
                )

    def run_scheduler_driven(self):
        """Sleep until AgentScheduler next_wake or pending CRITICAL wake."""
        self.initialize()
        log.info("Scheduler-driven trader loop active")
        while self._running:
            try:
                active = is_trader_operational()
                if not active:
                    wait_str = time_until_trading()
                    st = session_status()
                    log.info(
                        f"Outside MOEX operational window ({st.session_kind}). "
                        f"Next session ~{wait_str}"
                    )
                    for _ in range(300):
                        if not self._running:
                            break
                        time.sleep(1)
                    continue

                prices_data = self.market.get_all_prices() or {}
                current_prices = {
                    s: d["LAST"]
                    for s, d in prices_data.items()
                    if d.get("LAST") is not None
                }
                self._agent_background_tick(current_prices)

                events = self.wake_bus.get_pending_events()
                critical = [e for e in events if (e.priority or "").upper() == "CRITICAL"]
                if events:
                    tickers = sorted({e.secid.upper() for e in events if e.secid})
                    self.run_cycle(wake_events=events, trigger_tickers=tickers)
                elif self.scheduled_review_due():
                    self._last_scheduled_review = datetime.now(MSK)
                    self.run_cycle(scheduled_review=True)
                else:
                    next_wake = self._scheduler.compute_next_wake()
                    sleep_s = self._scheduler.sleep_seconds_until(next_wake)
                    log.info(
                        f"Scheduler sleep {sleep_s:.0f}s until {next_wake.strftime('%H:%M:%S')}"
                    )
                    steps = max(1, int(sleep_s))
                    for _ in range(steps):
                        if not self._running:
                            break
                        if critical or self.wake_bus.get_pending_events():
                            break
                        time.sleep(1)
            except KeyboardInterrupt:
                self.stop()
            except Exception as e:
                log.error(f"Scheduler loop error: {e}", exc_info=True)
                time.sleep(60)
        log.info("MoexTrade AI shutting down")

    def run(self):
        if config.ENABLE_AGENT_SCHEDULER:
            self.run_scheduler_driven()
            return
        if config.ENABLE_EVENT_DRIVEN_TRADING:
            self.run_event_driven()
            log.info("MoexTrade AI shutting down")
            return

        self.initialize()
        st = session_status()
        log.info(
            f"MOEX schedule: weekday {config.MARKET_WEEKDAY_OPEN}-"
            f"{config.MARKET_WEEKDAY_CLOSE}, short "
            f"{config.MARKET_SHORT_OPEN}-{config.MARKET_SHORT_CLOSE} MSK "
            f"(preopen {config.AGENT_PREOPEN_MINUTES}m, stop "
            f"{config.AGENT_STOP_BEFORE_CLOSE_MINUTES}m before close)"
        )
        log.info(f"Cycle interval: {config.CYCLE_INTERVAL_MINUTES} min")

        while self._running:
            try:
                if is_trader_operational():
                    self.run_cycle()
                    for _ in range(config.CYCLE_INTERVAL_MINUTES * 60):
                        if not self._running:
                            break
                        time.sleep(1)
                else:
                    wait_str = time_until_trading()
                    log.info(f"Outside trading hours. Next session ~{wait_str}")
                    for _ in range(300):
                        if not self._running:
                            break
                        time.sleep(1)
            except KeyboardInterrupt:
                self.stop()
            except Exception as e:
                log.error(f"Cycle error: {e}", exc_info=True)
                time.sleep(60)

        log.info("MoexTrade AI shutting down")


def main():
    bot = MoexTradeBot()

    def signal_handler(sig, frame):
        bot.stop()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    bot.run()


if __name__ == "__main__":
    main()
