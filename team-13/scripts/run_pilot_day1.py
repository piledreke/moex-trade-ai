#!/usr/bin/env python3
"""Pilot Day 1: bounded scheduler-driven DRY_RUN simulation + report.

Usage (from team-13/):
  python3 scripts/run_pilot_day1.py
  PILOT_ENV_FILE=.env.pilot python3 scripts/run_pilot_day1.py --max-cycles 6
"""

from __future__ import annotations

import argparse
import importlib
import logging
import os

log = logging.getLogger("pilot_day1")
import sys
import time as time_mod
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

_TRADER = Path(__file__).resolve().parents[1]
for p in (_TRADER.parent / "shared", _TRADER):
    if p.is_dir() and str(p) not in sys.path:
        sys.path.insert(0, str(p))


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Pilot env not found: {path}")
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ[k.strip()] = v.strip()


def _reload_config():
    import config as cfg

    importlib.reload(cfg)
    return cfg


def _mock_bot_services(bot) -> None:
    bot.news_client.get_all_signals = MagicMock(return_value={})
    bot.tech_client.get_recommendations = MagicMock(return_value={})
    bot.tech_client.get_market_context = MagicMock(return_value={})
    bot.tech_client.get_features_batch = MagicMock(return_value={})
    bot.market.get_all_prices = MagicMock(
        return_value={
            "SBER": {"LAST": 250.0},
            "GAZP": {"LAST": 120.0},
        }
    )
    bot.arena.get_cash_balance = MagicMock(return_value=1_000_000.0)
    bot.arena.get_positions = MagicMock(return_value=[])
    bot.arena.get_trades = MagicMock(return_value=[])


def run_bounded_scheduler(
    bot,
    *,
    max_cycles: int,
    stats,
) -> None:
    """One scheduler iteration body (mirrors main.run_scheduler_driven inner loop)."""
    import config
    from main import is_trading_time

    bot.initialize()
    iteration = 0
    while bot._running and iteration < max_cycles:
        iteration += 1
        active = is_trading_time() or bool(bot.portfolio.positions)
        if not active:
            stats.warnings.append("Outside trading hours — pilot forced active via patch")
            continue

        prices_data = bot.market.get_all_prices() or {}
        current_prices = {
            s: d["LAST"]
            for s, d in prices_data.items()
            if d.get("LAST") is not None
        }
        bot._agent_background_tick(current_prices)

        events = bot.wake_bus.get_pending_events()
        critical = [e for e in events if (e.priority or "").upper() == "CRITICAL"]
        if events:
            tickers = sorted({e.secid.upper() for e in events if e.secid})
            bot.run_cycle(wake_events=events, trigger_tickers=tickers)
        elif bot.scheduled_review_due():
            bot._last_scheduled_review = datetime.now(
                timezone(timedelta(hours=3))
            )
            bot.run_cycle(scheduled_review=True)
        else:
            next_wake = bot._scheduler.compute_next_wake()
            sleep_s = bot._scheduler.sleep_seconds_until(next_wake)
            stats.scheduler_sleeps.append(sleep_s)
            stats.next_wake_samples.append(next_wake.isoformat())
            if critical or bot.wake_bus.get_pending_events():
                continue
            # Pilot: advance virtual clock by sleeping once (no 1s loop)
            time_mod.sleep(0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Pilot Day 1 scheduler simulation")
    parser.add_argument(
        "--env",
        default=os.environ.get("PILOT_ENV_FILE", ".env.pilot"),
        help="Path to pilot env file",
    )
    parser.add_argument("--max-cycles", type=int, default=None)
    parser.add_argument(
        "--report",
        default="reports/pilot_day1.md",
        help="Output markdown report path",
    )
    args = parser.parse_args()

    env_path = _TRADER / args.env
    _load_env_file(env_path)
    cfg = _reload_config()

    max_cycles = args.max_cycles or int(os.environ.get("PILOT_MAX_CYCLES", "8"))
    sim_minutes = int(os.environ.get("PILOT_SIM_MINUTES", "30"))
    db_path = os.environ.get("PILOT_LEDGER_DB", "data/pilot_day1.sqlite3")
    if not Path(db_path).is_absolute():
        db_path = str(_TRADER / db_path)

    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    if Path(db_path).is_file():
        Path(db_path).unlink()

    os.environ["LEDGER_DB_PATH"] = db_path
    cfg = _reload_config()

    from scripts.pilot_metrics import (
        PilotRunStats,
        baseline_cron_cycles,
        format_report,
        load_stats_from_ledger,
    )

    stats = PilotRunStats()
    log_lines: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_lines.append(self.format(record))

    root = logging.getLogger()
    cap = _Capture()
    cap.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    root.addHandler(cap)

    legacy_calls = {"n": 0}

    def _count_legacy(*a, **kw):
        legacy_calls["n"] += 1
        raise AssertionError("legacy DecisionEngine should not run in pilot")

    from main import MoexTradeBot
    from orchestration.agentic_decision_engine import AgenticDecisionEngine
    from orchestration.decision_engine import DecisionEngine

    async def _fast_agentic_cycle(self, **kwargs):
        return []

    with patch("main.is_trading_time", return_value=True), patch.object(
        DecisionEngine, "__init__", side_effect=_count_legacy
    ), patch.object(
        AgenticDecisionEngine, "collect_snapshots", return_value=({}, {})
    ), patch.object(
        AgenticDecisionEngine, "run_cycle_decision", _fast_agentic_cycle
    ), patch.object(
        AgenticDecisionEngine, "run_targeted_cycle", _fast_agentic_cycle
    ), patch("time.sleep", return_value=None):
        bot = MoexTradeBot()
        _mock_bot_services(bot)
        bot.news_client.health = MagicMock(return_value={"status": "ok"})
        bot.tech_client.health = MagicMock(return_value={"status": "ok"})
        bot.news_client.get_recent_news = MagicMock(return_value=[])
        bot.initialize = lambda: log.info("Pilot init (services mocked)")
        bot.arena.buy = MagicMock(wraps=bot.arena.buy)
        bot.arena.sell = MagicMock(wraps=bot.arena.sell)

        # Seed one wake for wake-metrics
        bot.wake_bus.create_event(
            "SCHEDULED_REVIEW",
            secid="SBER",
            priority="MEDIUM",
            payload={"pilot": True},
        )

        try:
            run_bounded_scheduler(bot, max_cycles=max_cycles, stats=stats)
        except AssertionError:
            stats.errors.append("Legacy DecisionEngine was invoked during pilot run")
        finally:
            stats.legacy_engine_calls = legacy_calls["n"]
            stats.arena_buy_calls = getattr(bot.arena.buy, "call_count", 0)
            stats.arena_sell_calls = getattr(bot.arena.sell, "call_count", 0)
            bot.stop()

    root.removeHandler(cap)

    ledger_stats = load_stats_from_ledger(db_path)
    stats.cycles_run = ledger_stats.cycles_run or bot._cycle_count
    stats.wake_events_by_type.update(ledger_stats.wake_events_by_type)
    stats.llm_calls_by_component.update(ledger_stats.llm_calls_by_component)
    stats.decisions_by_action.update(ledger_stats.decisions_by_action)
    stats.intent_actions.update(ledger_stats.intent_actions)
    stats.dry_run_executions = ledger_stats.dry_run_executions
    stats.warnings.extend(ledger_stats.warnings)
    if not stats.next_wake_samples:
        stats.next_wake_samples = ledger_stats.next_wake_samples

    env_summary = {
        "DRY_RUN": str(cfg.DRY_RUN),
        "ENABLE_AGENT_SCHEDULER": str(cfg.ENABLE_AGENT_SCHEDULER),
        "ENABLE_NEXT_WAKE_POLICY": str(cfg.ENABLE_NEXT_WAKE_POLICY),
        "ENABLE_AGENTIC_DECISIONS": str(cfg.ENABLE_AGENTIC_DECISIONS),
        "DISABLE_LEGACY_DECISION_ENGINE": str(cfg.DISABLE_LEGACY_DECISION_ENGINE),
        "ENABLE_CASCADE_WAKE_HANDLING": str(cfg.ENABLE_CASCADE_WAKE_HANDLING),
        "ENABLE_SHORT_TRADING": str(cfg.ENABLE_SHORT_TRADING),
        "LEDGER_DB_PATH": db_path,
        "PILOT_MAX_CYCLES": str(max_cycles),
    }

    baseline = baseline_cron_cycles(sim_minutes, interval_minutes=5)
    report = format_report(
        stats,
        env_summary=env_summary,
        sim_minutes=sim_minutes,
        baseline_cycles=baseline,
        log_excerpt=log_lines,
    )

    report_path = _TRADER / args.report
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    print(f"Pilot report written: {report_path}")
    print(f"Cycles: {stats.cycles_run}, baseline estimate: {baseline}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
