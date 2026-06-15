#!/usr/bin/env python3
"""Smoke: daily drawdown triggers auto kill block."""
import sys
import tempfile
from pathlib import Path

_TRADER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TRADER))

from datetime import datetime, timedelta, timezone

import config  # noqa: E402
from risk.aggressive_guard import AggressiveGuard  # noqa: E402
from storage.ledger import Ledger  # noqa: E402

MSK = timezone(timedelta(hours=3))


def main() -> int:
    config.AGGRESSIVE_AUTO_KILL_DRAWDOWN = True
    config.HARD_DAILY_DRAWDOWN_PCT = 2.5
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "smoke.sqlite3"
        monkeypatch_db = str(db)
        import os

        os.environ["LEDGER_DB_PATH"] = monkeypatch_db
        g = AggressiveGuard(Ledger(monkeypatch_db))
        g.ledger.set_bot_state("day_start_date", datetime.now(MSK).date().isoformat())
        g.ledger.set_bot_state("day_start_equity", "1000000")
        r = g.check_entry_block("SBER", "BUY", {"equity_rub": 970_000})
        assert r is not None, "expected drawdown block"
        print("OK: drawdown kill block")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
