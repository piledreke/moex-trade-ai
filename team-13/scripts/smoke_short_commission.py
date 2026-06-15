#!/usr/bin/env python3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from risk.trading_economics import net_pnl_rub


def main() -> int:
    entry = 100_000.0
    exit_val = 99_500.0
    gross = 500.0
    net, comm = net_pnl_rub(gross, entry, exit_val)
    assert net < gross
    assert comm > 0
    print(f"OK: short symmetric net={net:.2f} commission={comm:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
