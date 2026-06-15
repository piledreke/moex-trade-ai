#!/usr/bin/env python3
"""Smoke: generate aggressive_pilot.md report."""
import subprocess
import sys
from pathlib import Path

_TRADER = Path(__file__).resolve().parents[1]


def main() -> int:
    script = _TRADER / "scripts" / "run_aggressive_dry_run.py"
    r = subprocess.run(
        [sys.executable, str(script), "--report", str(_TRADER / "reports" / "aggressive_pilot.md")],
        cwd=str(_TRADER),
        check=False,
    )
    return r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
