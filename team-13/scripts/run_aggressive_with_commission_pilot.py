#!/usr/bin/env python3
"""Pilot report stub with commission metrics."""
from __future__ import annotations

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

MSK = timezone(timedelta(hours=3))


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
    _load_env(_TRADER / ".env")
    _load_env(_TRADER / os.environ.get("PILOT_ENV_FILE", ".env.aggressive"))
    import importlib
    import config as cfg

    importlib.reload(cfg)
    from storage.commission_tracker import CommissionTracker
    from storage.ledger import Ledger

    ledger = Ledger(cfg.LEDGER_DB_PATH)
    equity = float(cfg.INITIAL_CAPITAL)
    snap = CommissionTracker(ledger).commission_snapshot(equity)
    now = datetime.now(MSK).isoformat()
    body = f"""# Aggressive DRY_RUN with commission

Generated: {now}

## Metrics (§9)

| Metric | Value |
|--------|-------|
| Total trades today | — |
| Gross PnL | — |
| Total commissions | {snap.get('daily_commission_paid_rub')} RUB ({snap.get('daily_commission_spent_pct')}%) |
| Net PnL | — |
| Win rate (net) | — |
| Avg net PnL / trade | — |
| Commission / gross | — |
| Rejected (commission rules) | see risk_validation |

## Config

- ARENA_COMMISSION_PCT: {cfg.ARENA_COMMISSION_PCT}
- Round-trip: {cfg.ARENA_ROUND_TRIP_COST_PCT * 100:.3f}%
- MIN profitable move: {cfg.ARENA_MIN_PROFITABLE_MOVE_PCT * 100:.2f}%
- Daily commission budget: {cfg.DAILY_COMMISSION_BUDGET_PCT * 100:.1f}%

Run live stack with `PILOT_ENV_FILE=.env.aggressive` and monitor `/api/commission_metrics`.
"""
    out = _TRADER / "reports" / "aggressive_with_commission_pilot.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
