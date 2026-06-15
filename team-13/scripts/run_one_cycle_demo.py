#!/usr/bin/env python3
"""Run a single orchestrator cycle (optionally ignore trading session for demo)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# trader root on PYTHONPATH
_TRADER = Path(__file__).resolve().parents[1]
if str(_TRADER) not in sys.path:
    sys.path.insert(0, str(_TRADER))
_SHARED = _TRADER.parent / "shared"
if _SHARED.is_dir() and str(_SHARED) not in sys.path:
    sys.path.insert(0, str(_SHARED))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--force-session",
        action="store_true",
        help="Treat as inside trading session (for evening demos)",
    )
    args = parser.parse_args()

    if args.force_session:
        import main as main_mod

        main_mod.is_trading_time = lambda: True  # type: ignore[method-assign]

    from main import MoexTradeBot

    bot = MoexTradeBot()
    bot.initialize()
    bot.run_cycle()
    print("\n--- cycle done; check dashboard dialogue or trader_worker.log ---")


if __name__ == "__main__":
    main()
