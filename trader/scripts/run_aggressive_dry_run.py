#!/usr/bin/env python3
"""Pilot wrapper: load .env.aggressive and write report stub."""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

_TRADER = Path(__file__).resolve().parents[1]
_PROJECT = _TRADER.parent
_SHARED = _PROJECT / "shared"
sys.path.insert(0, str(_TRADER))
if _SHARED.is_dir():
    sys.path.insert(0, str(_SHARED))


def _load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())


def main() -> int:
    parser = argparse.ArgumentParser(description="Aggressive intraday DRY_RUN pilot")
    parser.add_argument(
        "--env",
        default=os.environ.get("PILOT_ENV_FILE", ".env.aggressive"),
        help="Env overlay file",
    )
    parser.add_argument(
        "--report",
        default=str(_TRADER / "reports" / "aggressive_dry_run.md"),
    )
    args = parser.parse_args()
    _load_env(_TRADER / ".env")
    _load_env(_TRADER / args.env)

    import importlib
    import config as cfg_mod

    importlib.reload(cfg_mod)

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    MSK = timezone(timedelta(hours=3))
    now = datetime.now(MSK).isoformat()
    body = f"""# Aggressive DRY_RUN pilot

Generated: {now}

## Config snapshot

- ENABLE_AGGRESSIVE_INTRADAY: {cfg_mod.ENABLE_AGGRESSIVE_INTRADAY}
- DRY_RUN: {cfg_mod.DRY_RUN}
- HARD_DAILY_TRADE_LIMIT: {cfg_mod.HARD_DAILY_TRADE_LIMIT}
- MAX_TRADES_PER_CYCLE: {cfg_mod.MAX_TRADES_PER_CYCLE}
- MIN_ORDER_CASH_RUB: {cfg_mod.MIN_ORDER_CASH_RUB}
- MAX_SINGLE_ORDER_PCT: {cfg_mod.MAX_SINGLE_ORDER_PCT}

## Next steps

1. Run live stack with `PILOT_ENV_FILE=.env.aggressive` and `DRY_RUN=true`.
2. Monitor `/api/aggressive_metrics` on dashboard.
3. Review RiskGovernor rejections in ledger `risk_validation` table.

"""
    report_path.write_text(body, encoding="utf-8")
    print(f"Wrote {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
