#!/usr/bin/env python3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from risk.trading_economics import commission_rub, net_pnl_rub


def main() -> int:
    entry = 100_000.0
    exit_val = 100_500.0
    gross = 500.0
    net, comm = net_pnl_rub(gross, entry, exit_val)
    assert abs(commission_rub(entry) + commission_rub(exit_val) - comm) < 0.01
    assert 380 < net < 420, (net, comm)
    print(f"OK: gross={gross} commission={comm:.2f} net={net:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
