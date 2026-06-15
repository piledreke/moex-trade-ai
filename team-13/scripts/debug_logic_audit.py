#!/usr/bin/env python3
"""Runtime audit: bar counts, data quality, env wiring. Writes NDJSON to debug log."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
MOEX = PROJECT / "MoexTradingAgent"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(MOEX))
sys.path.insert(0, str(PROJECT / "shared"))

LOG_PATH = PROJECT / ".cursor" / "debug-e4850d.log"
SESSION = "e4850d"
RUN_ID = os.environ.get("DEBUG_RUN_ID", "audit-1")


def _log(location: str, message: str, data: dict, hypothesis_id: str) -> None:
    payload = {
        "sessionId": SESSION,
        "runId": RUN_ID,
        "hypothesisId": hypothesis_id,
        "location": location,
        "message": message,
        "data": data,
        "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000),
    }
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def audit_db_candles(db_path: Path, secid: str = "SBER") -> None:
    if not db_path.is_file():
        _log(
            "debug_logic_audit:db",
            "tech db missing",
            {"path": str(db_path)},
            "A",
        )
        return
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        """
        SELECT interval_min, COUNT(*) AS cnt
        FROM intraday_candles WHERE secid=? GROUP BY interval_min ORDER BY interval_min
        """,
        (secid,),
    ).fetchall()
    conn.close()
    counts = {str(r[0]): r[1] for r in rows}
    targets = {"1": 16593, "10": 78, "60": 120, "24": 30}
    shortfalls = {}
    for k, target in targets.items():
        actual = counts.get(k, 0)
        if k == "60":
            # 4h needs ~4× target 1h bars
            shortfalls["4h_resample"] = {
                "actual_1h": actual,
                "expected_4h": target,
                "actual_4h_approx": actual // 4,
            }
        elif actual < target * 0.8:
            shortfalls[k] = {"actual": actual, "target": target}
    _log(
        "debug_logic_audit:db",
        "candle counts vs targets",
        {"secid": secid, "counts": counts, "shortfalls": shortfalls},
        "A",
    )


def audit_feature_builder(db_path: Path, secid: str = "SBER") -> None:
    import config as team_config
    from prompt_framework.bars_config import parse_bars_by_timeframe

    os.environ.setdefault("DB_PATH", str(db_path))
    bars_raw = getattr(team_config, "AGENT_BARS_BY_TIMEFRAME", None) or os.environ.get(
        "AGENT_BARS_BY_TIMEFRAME", ""
    )
    if isinstance(bars_raw, dict):
        bars_by_tf = bars_raw
    else:
        bars_by_tf = parse_bars_by_timeframe(bars_raw)
    full_tail = int(getattr(team_config, "AGENT_BARS_FULL_TAIL", 12) or 12)
    candle_days = int(getattr(team_config, "CANDLE_RETENTION_TRADING_DAYS", 65) or 65)

    from app.storage.repository import Repository
    from app.storage.db import get_database
    from app.config import Settings

    settings = Settings(db_path=str(db_path))
    db = get_database(settings)
    repo = Repository(db)
    from app.features.feature_builder import FeatureBuilder

    fb = FeatureBuilder(
        repo,
        bars_by_tf=bars_by_tf,
        full_tail=full_tail,
        candle_trading_days=candle_days,
    )
    bundle = fb.build(secid)
    bar_audit = {}
    for tf, rows in (bundle.bars_compact or {}).items():
        target = bars_by_tf.get(tf, 12)
        bar_audit[tf] = {
            "compact_rows": len(rows),
            "target": target,
            "tf_bars_field": (bundle.timeframes.get(tf) or {}).get("bars"),
            "shortfall": len(rows) < target * 0.8,
        }
    _log(
        "debug_logic_audit:feature_builder",
        "FeatureBundle bar audit",
        {
            "secid": secid,
            "candle_trading_days": candle_days,
            "bars_by_tf": bars_by_tf,
            "bar_audit": bar_audit,
            "data_quality": bundle.data_quality,
            "bar_shortfalls": bundle.data_quality.get("bar_shortfalls"),
            "bars_ok": bundle.data_quality.get("bars_ok"),
        },
        "A",
    )
    _log(
        "debug_logic_audit:feature_builder",
        "4h resample sanity",
        {
            "4h_bars": bar_audit.get("4h", {}),
            "1h_bars": bar_audit.get("1h", {}),
        },
        "D",
    )


def audit_workers_env() -> None:
    from runtime.workers import _pick_env

    keys = [
        "AGENT_BARS_BY_TIMEFRAME",
        "AGENT_BARS_FULL_TAIL",
        "CANDLE_RETENTION_TRADING_DAYS",
        "CANDLE_BACKFILL_TRADING_DAYS",
        "AGENT_TIMEFRAMES",
    ]
    present = {k: os.environ.get(k) for k in keys if os.environ.get(k)}
    picked = _pick_env("CANDLE_", "AGENT_BARS", "AGENT_TIMEFRAMES")
    _log(
        "debug_logic_audit:workers",
        "moex env keys",
        {"env_present": present, "picked_for_moex": list(picked.keys())},
        "E",
    )


def audit_replanner_portfolio() -> None:
    from unittest.mock import MagicMock

    from alerting.alert_replanner import AlertReplanner

    arena = MagicMock()
    arena.get_cash_balance.return_value = 750_000.0
    arena.get_positions.return_value = [
        {"secid": "SBER", "position": 50, "average_price": 250.0},
    ]
    market = MagicMock()
    market.get_all_prices.return_value = {"SBER": {"LAST": 260.0}}

    repl = AlertReplanner(store=MagicMock(), bus=MagicMock(), market=market, arena=arena)
    ps = repl._default_portfolio_state()
    _log(
        "debug_logic_audit:replanner",
        "arena-synced portfolio state",
        {
            "positions_count": len(ps.get("positions") or {}),
            "cash_rub": ps.get("cash_rub"),
            "equity_rub": ps.get("equity_rub"),
            "uses_arena_sync": True,
        },
        "C",
    )


def audit_risk_min_order() -> None:
    import config
    from agents.schemas import TradeIntent
    from risk.risk_governor import RiskGovernor
    from risk.trade_budget import TradeBudget

    gov = RiskGovernor(TradeBudget(0))
    intent = TradeIntent(
        intent_id="audit-1",
        secid="SBER",
        action="BUY",
        cash_rub=30_000,
        priority="MEDIUM",
        reasoning="audit",
        source_agent_thesis="audit",
    )
    portfolio = {
        "cash_rub": 500_000,
        "equity_rub": 1_000_000,
        "positions": {},
        "prices": {"SBER": 250.0},
        "_allow_buys": True,
    }
    validated = gov.validate_trade_intent(
        intent, portfolio, algopack_stale=False, marketdata_stale=False
    )
    _log(
        "debug_logic_audit:risk",
        "30k buy vs MIN_ORDER",
        {
            "MIN_ORDER_CASH_RUB": config.MIN_ORDER_CASH_RUB,
            "status": validated.status,
            "reason": getattr(validated, "reason", None) or validated.model_dump().get("reason"),
            "cash_rub": validated.cash_rub,
        },
        "F",
    )


def main() -> None:
    db = ROOT / "data" / "tech_agent.sqlite3"
    audit_db_candles(db)
    try:
        audit_feature_builder(db)
    except Exception as exc:
        _log("debug_logic_audit:feature_builder", "build failed", {"error": str(exc)}, "A")
    audit_workers_env()
    audit_replanner_portfolio()
    audit_risk_min_order()
    print(f"Audit complete → {LOG_PATH}")


if __name__ == "__main__":
    main()
