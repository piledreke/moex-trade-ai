#!/usr/bin/env python3
"""Backfill (ALGOPACK + candles) + run policy-aware backtest.

Usage:
  python3 scripts/run_april_backtest.py
  python3 scripts/run_april_backtest.py --skip-backfill
  python3 scripts/run_april_backtest.py --candles-only   # ISS candles only

Policy env (see MoexTradingAgent/app/strategy/backtest_policy.py):
  BT_ENTRY_START, BT_ENTRY_BLACKOUT_END, BT_MAX_NEW_ENTRIES_PER_DAY
  BT_REGIME_ENABLED, BT_EXIT_TP_PCT, BT_EXIT_SL_PCT, ...
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time as time_mod
from datetime import date, time
from pathlib import Path

_TRADER = Path(__file__).resolve().parents[1]
_MOEX = _TRADER.parent / "MoexTradingAgent"
for p in (_TRADER.parent / "shared", _MOEX, _TRADER):
    if p.is_dir() and str(p) not in sys.path:
        sys.path.insert(0, str(p))


def _load_trader_env() -> None:
    env_path = _TRADER / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description="April 2026 backtest simulation")
    parser.add_argument("--from", dest="date_from", default="2026-04-01")
    parser.add_argument("--till", dest="date_till", default="2026-04-30")
    parser.add_argument("--skip-backfill", action="store_true")
    parser.add_argument(
        "--db",
        default=str(_TRADER / "data" / "backtest_april_2026.sqlite3"),
        help="Separate SQLite file (do not use live tech_agent DB while stack runs)",
    )
    parser.add_argument(
        "--candles-only",
        action="store_true",
        help="Skip ALGOPACK datasets (public ISS candles only)",
    )
    parser.add_argument("--sleep-sec", type=float, default=2.0)
    args = parser.parse_args()
    _load_trader_env()

    if args.candles_only:
        os.environ["BT_USE_ALGOPACK_FEATURES"] = "false"

    d_from = date.fromisoformat(args.date_from)
    d_till = date.fromisoformat(args.date_till)
    bf_from = date(2026, 3, 24)
    bf_till = date(2026, 5, 5)

    os.environ["DB_PATH"] = args.db

    from app.clients.moex_client import MoexClient
    from app.config import get_settings, reload_settings
    from app.ingestion.backfill import Backfiller
    from app.storage.db import get_database
    from app.storage.repository import Repository
    from app.backtest import Backtester
    from app.strategy.backtest_policy import BacktestPolicy

    reload_settings()
    settings = get_settings()
    policy = BacktestPolicy.from_env()
    db = get_database()
    repo = Repository(db)
    client = MoexClient(settings)

    universe = settings.universe
    has_token = client.has_token
    print(f"Universe: {len(universe)} tickers")
    print(f"ALGOPACK token: {'yes' if has_token else 'NO — candles only'}")
    print(f"Backfill range: {bf_from} .. {bf_till}")
    print(f"Backtest period: {d_from} .. {d_till}")
    print(
        f"Policy: entry {policy.portfolio.entry_window_start}-"
        f"{policy.portfolio.entry_window_end}, "
        f"max_new/day={policy.portfolio.max_new_entries_per_day}, "
        f"regime={'on' if policy.regime.enabled else 'off'}, "
        f"algopack_features={policy.use_algopack_features}"
    )

    if not args.skip_backfill:
        bf = Backfiller(repo, client, settings)
        for i, secid in enumerate(universe, 1):
            print(f"[{i}/{len(universe)}] backfill {secid}...", flush=True)
            if args.candles_only or not has_token:
                from app.ingestion.normalizers import normalize_candles

                try:
                    rows = client.fetch_candles(
                        secid=secid,
                        date_from=bf_from,
                        date_till=bf_till,
                        interval=10,
                        max_pages=50,
                    )
                    n = repo.save_intraday_candles(
                        normalize_candles(rows, secid, interval_min=10)
                    )
                    print(f"  candles={n}")
                except Exception as exc:
                    print(f"  candles FAILED: {exc}")
            else:
                counts = bf.backfill_ticker_range(secid, bf_from, bf_till)
                print(
                    f"  candles={counts.get('candles', 0)} "
                    f"tradestats={counts.get('tradestats', 0)} "
                    f"obstats={counts.get('obstats', 0)}"
                )
            time_mod.sleep(args.sleep_sec)
        client.close()
    else:
        client.close()

    bt = Backtester(repo, settings, policy=policy)
    session_end = time(23, 59)
    try:
        sh, sm = os.environ.get("TRADE_SESSION_END", "18:40").split(":")
        session_end = time(int(sh), int(sm))
    except ValueError:
        pass

    min_score = policy.min_score_floor
    min_conf = float(os.environ.get("MIN_CONFIDENCE_BUY", "0.42"))
    print(f"Entry gates: score>={min_score}, confidence>={min_conf}")

    result = bt.run(
        d_from,
        d_till,
        universe=universe,
        session_start=time(10, 0),
        session_end=session_end,
        order_cash_rub=float(os.environ.get("DEFAULT_ORDER_CASH_RUB", "20000")),
        initial_capital_rub=float(os.environ.get("INITIAL_CAPITAL_RUB", "1000000")),
        buy_score_threshold=min_score,
        min_confidence_buy=min_conf,
    )

    out_dir = Path(os.environ.get("DATA_DIR", _TRADER / "data"))
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "backtest_april_2026.json"
    trades_path = out_dir / "backtest_april_2026_trades.json"

    payload = {
        "summary": result.summary,
        "trades": [
            {
                "secid": t.secid,
                "entry_time": t.entry_time.isoformat() if t.entry_time else None,
                "exit_time": t.exit_time.isoformat() if t.exit_time else None,
                "entry_price": t.entry_price,
                "exit_price": t.exit_price,
                "pnl_pct": t.pnl_pct,
                "pnl_rub": t.pnl_rub,
                "score": t.score_at_entry,
                "confidence": t.confidence_at_entry,
                "bars_held": t.bars_held,
                "exit_reason": t.exit_reason,
                "regime": t.regime_label,
            }
            for t in result.trades
        ],
    }
    report_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    trades_path.write_text(
        json.dumps(payload["trades"], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n=== BACKTEST SUMMARY ===")
    print(json.dumps(result.summary, ensure_ascii=False, indent=2))
    print(f"\nReport: {report_path}")
    print(f"Trades: {trades_path}")


if __name__ == "__main__":
    main()
