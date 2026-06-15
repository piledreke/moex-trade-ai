#!/usr/bin/env python3
"""Read-only health audit for running moex-trade-stack container."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
CONTAINER = os.environ.get("DOCKER_CONTAINER", "moex-trade-stack")
UNIVERSE = os.environ.get(
    "TICKERS",
    "LKOH,SBER,ROSN,GAZP,VTBR,YDEX,PLZL,T,NVTK,X5,GMKN,MGNT,ALRS,AFLT,CHMF,NLMK,MOEX,SNGSP,MTSS,PIKK",
)
LOG_PATTERNS = re.compile(
    r"ERROR|TypeError|Connection refused|parse failed|Scheduler loop error|"
    r"disk I/O error|429 Client Error|circuit open|500 Server Error",
    re.I,
)


@dataclass
class Section:
    name: str
    status: str = "PASS"
    lines: list[str] = field(default_factory=list)

    def warn(self, msg: str) -> None:
        self.lines.append(f"  WARN: {msg}")
        if self.status == "PASS":
            self.status = "WARN"

    def fail(self, msg: str) -> None:
        self.lines.append(f"  FAIL: {msg}")
        self.status = "FAIL"

    def ok(self, msg: str) -> None:
        self.lines.append(f"  OK: {msg}")


def _http_json(url: str, timeout: float = 8.0) -> tuple[int | None, Any]:
    try:
        with urlopen(url, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(body) if body.strip().startswith("{") else body
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
        return None, str(e)


def _docker_running() -> Section:
    sec = Section("docker")
    try:
        out = subprocess.check_output(
            ["docker", "inspect", "-f", "{{.State.Status}}|{{.State.Health.Status}}", CONTAINER],
            text=True,
            stderr=subprocess.STDOUT,
        ).strip()
        status, health = (out.split("|") + ["unknown"])[:2]
        if status != "running":
            sec.fail(f"container status={status}")
        else:
            sec.ok(f"{CONTAINER} running, health={health}")
        dns = subprocess.check_output(
            ["docker", "exec", CONTAINER, "cat", "/etc/resolv.conf"],
            text=True,
            stderr=subprocess.STDOUT,
        )
        for line in dns.splitlines():
            if line.startswith("nameserver"):
                sec.lines.append(f"    {line.strip()}")
    except subprocess.CalledProcessError as e:
        sec.fail(str(e.output if hasattr(e, "output") else e))
    return sec


def _api_health() -> Section:
    sec = Section("http_health")
    for name, port, path in [
        ("api", 9000, "/health"),
        ("tech", 8080, "/health"),
        ("news", 8090, "/health"),
    ]:
        code, body = _http_json(f"http://127.0.0.1:{port}{path}")
        if code != 200:
            sec.fail(f"{name} :{port}{path} -> {code} {body}")
            continue
        if isinstance(body, dict):
            sec.ok(f"{name} status={body.get('status', 'ok')}")
            if name == "tech" and body.get("candle_preflight_ok") is False:
                sec.warn("candle_preflight_ok=false")
        else:
            sec.ok(f"{name} HTTP {code}")
    code, body = _http_json("http://127.0.0.1:9000/status", timeout=10)
    if code == 200 and isinstance(body, dict):
        sec.ok(f"dry_run={body.get('dry_run')} kill_switch={body.get('kill_switch')}")
    else:
        sec.warn(f"/status -> {code}")
    return sec


def _features_batch() -> Section:
    sec = Section("features_batch")
    for label, secids, tmo in [
        ("2_tickers", "SBER,GAZP", 45.0),
        ("20_tickers", UNIVERSE, 90.0),
    ]:
        t0 = time.monotonic()
        code, _ = _http_json(
            f"http://127.0.0.1:8080/features/batch?secids={secids}&live=1",
            timeout=tmo,
        )
        elapsed = time.monotonic() - t0
        if code != 200:
            sec.fail(f"{label} HTTP {code} ({elapsed:.1f}s)")
        elif elapsed > 60:
            sec.warn(f"{label} HTTP 200 but slow ({elapsed:.1f}s)")
        else:
            sec.ok(f"{label} HTTP 200 in {elapsed:.1f}s")
    return sec


def _sqlite_snapshot() -> Section:
    sec = Section("sqlite")
    main_db = DATA_DIR / "main_agent.sqlite3"
    tech_db = DATA_DIR / "tech_agent.sqlite3"
    news_db = DATA_DIR / "news_parser.sqlite3"

    def q(db: Path, sql: str) -> Any:
        if not db.is_file():
            return None
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
            row = conn.execute(sql).fetchone()
            conn.close()
            return row[0] if row else 0
        except sqlite3.Error as e:
            sec.warn(f"{db.name}: {e}")
            return None

    alerts = q(main_db, "SELECT COUNT(*) FROM active_alerts WHERE status='active'")
    if alerts is not None:
        sec.ok(f"active_alerts={alerts}")
        if alerts < 4:
            sec.warn("replan may be incomplete (expected ~20 tickers over time)")
    wake = q(main_db, "SELECT COUNT(*) FROM wake_events")
    orders = q(main_db, "SELECT COUNT(*) FROM orders")
    if wake is not None:
        sec.lines.append(f"    wake_events={wake} orders={orders}")
    tickers = q(tech_db, "SELECT COUNT(DISTINCT secid) FROM intraday_candles")
    candles = q(tech_db, "SELECT COUNT(*) FROM intraday_candles")
    if tickers is not None:
        sec.ok(f"intraday_candles: {tickers} tickers, {candles} bars")
    posts = q(news_db, "SELECT COUNT(*) FROM posts") if news_db.is_file() else None
    if posts is not None:
        sec.lines.append(f"    news posts={posts}")
    return sec


def _log_scan() -> Section:
    sec = Section("logs_recent")
    log_dir = DATA_DIR / "logs"
    if not log_dir.is_dir():
        sec.warn(f"no log dir {log_dir}")
        return sec
    total_hits = 0
    for log_name in (
        "trader_worker.log",
        "alert_planner_worker.log",
        "alert_watcher_worker.log",
        "moex_ingest.log",
        "news_worker.log",
    ):
        path = log_dir / log_name
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]
        except OSError as e:
            sec.warn(f"{log_name}: {e}")
            continue
        hits = [ln for ln in lines if LOG_PATTERNS.search(ln)]
        if hits:
            total_hits += len(hits)
            sec.lines.append(f"    {log_name}: {len(hits)} issue line(s), last:")
            sec.lines.append(f"      {hits[-1][:200]}")
    if total_hits == 0:
        sec.ok("no critical patterns in last 400 lines per log")
    else:
        sec.warn(f"{total_hits} matching log lines (see above)")
    return sec


def main() -> int:
    print("=" * 60)
    print("  moex-trade-stack — container live audit")
    print("=" * 60)
    print(f"  DATA_DIR={DATA_DIR}")
    print(f"  CONTAINER={CONTAINER}\n")

    sections = [
        _docker_running(),
        _api_health(),
        _features_batch(),
        _sqlite_snapshot(),
        _log_scan(),
    ]

    critical = False
    for sec in sections:
        print(f"[{sec.status}] {sec.name}")
        for line in sec.lines:
            print(line)
        if sec.status == "FAIL":
            critical = True
        print()

    fails = sum(1 for s in sections if s.status == "FAIL")
    warns = sum(1 for s in sections if s.status == "WARN")
    print("=" * 60)
    print(f"  Summary: {fails} FAIL, {warns} WARN, {len(sections) - fails - warns} PASS")
    print("=" * 60)
    return 1 if critical else 0


if __name__ == "__main__":
    sys.exit(main())
