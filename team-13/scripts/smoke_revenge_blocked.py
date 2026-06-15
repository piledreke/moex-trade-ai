#!/usr/bin/env python3
"""Smoke: loss streak sets bot cooldown."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from risk.aggressive_guard import AggressiveGuard
from storage.ledger import Ledger


def main() -> int:
    config.ENABLE_AGGRESSIVE_INTRADAY = True
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "s.sqlite3")
        g = AggressiveGuard(Ledger(db))
        for _ in range(5):
            g.record_trade_outcome(-500, won=False)
        assert g.ledger.get_bot_state("bot_cooldown_until")
        print("OK: bot cooldown after loss streak")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
