"""Collect pilot-run metrics from ledger and in-memory counters."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass
class PilotRunStats:
    cycles_run: int = 0
    scheduler_sleeps: list[float] = field(default_factory=list)
    next_wake_samples: list[str] = field(default_factory=list)
    wake_events_by_type: Counter = field(default_factory=Counter)
    llm_calls_by_component: Counter = field(default_factory=Counter)
    decisions_by_action: Counter = field(default_factory=Counter)
    intent_actions: Counter = field(default_factory=Counter)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    legacy_engine_calls: int = 0
    arena_buy_calls: int = 0
    arena_sell_calls: int = 0
    dry_run_executions: int = 0


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def load_stats_from_ledger(db_path: str) -> PilotRunStats:
    stats = PilotRunStats()
    path = Path(db_path)
    if not path.is_file():
        stats.warnings.append(f"Ledger not found: {db_path}")
        return stats

    with _connect(db_path) as conn:
        stats.cycles_run = _scalar(
            conn, "SELECT COUNT(*) FROM agent_cycles"
        )
        for row in conn.execute(
            "SELECT event_type, COUNT(*) AS c FROM wake_events GROUP BY event_type"
        ):
            stats.wake_events_by_type[row["event_type"]] = row["c"]

        for row in conn.execute(
            """
            SELECT component, COUNT(*) AS c FROM llm_calls
            GROUP BY component
            """
        ):
            stats.llm_calls_by_component[row["component"] or "unknown"] = row["c"]

        for row in conn.execute(
            """
            SELECT action, COUNT(*) AS c FROM decisions
            WHERE status IN ('executed','dry_run','approved','candidate')
            GROUP BY action
            """
        ):
            stats.decisions_by_action[row["action"]] = row["c"]

        for row in conn.execute(
            """
            SELECT json_extract(risk_payload_json, '$.intent_action') AS ia,
                   COUNT(*) AS c
            FROM decisions
            WHERE risk_payload_json IS NOT NULL
              AND json_extract(risk_payload_json, '$.intent_action') IS NOT NULL
            GROUP BY ia
            """
        ):
            if row["ia"]:
                stats.intent_actions[row["ia"]] = row["c"]

        for row in conn.execute(
            "SELECT status, COUNT(*) AS c FROM decisions GROUP BY status"
        ):
            if row["status"] == "dry_run":
                stats.dry_run_executions = row["c"]

        for row in conn.execute(
            """
            SELECT next_wake_at FROM agent_schedule
            ORDER BY next_wake_at
            """
        ):
            stats.next_wake_samples.append(row["next_wake_at"])

    return stats


def _scalar(conn: sqlite3.Connection, sql: str) -> int:
    row = conn.execute(sql).fetchone()
    return int(row[0]) if row else 0


def baseline_cron_cycles(sim_minutes: int, interval_minutes: int = 5) -> int:
    """How many fixed-interval cycles would run in the same window."""
    if interval_minutes <= 0:
        return 0
    return max(1, sim_minutes // interval_minutes)


def format_report(
    stats: PilotRunStats,
    *,
    env_summary: dict[str, str],
    sim_minutes: int,
    baseline_cycles: int,
    log_excerpt: list[str],
) -> str:
    wake_lines = "\n".join(
        f"| {k} | {v} |" for k, v in sorted(stats.wake_events_by_type.items())
    ) or "| (none) | 0 |"

    llm_lines = "\n".join(
        f"| {k} | {v} |" for k, v in sorted(stats.llm_calls_by_component.items())
    ) or "| (none) | 0 |"

    dec_lines = "\n".join(
        f"| {k} | {v} |" for k, v in sorted(stats.decisions_by_action.items())
    ) or "| (none) | 0 |"

    intent_lines = "\n".join(
        f"| {k} | {v} |" for k, v in sorted(stats.intent_actions.items())
    ) or "| (none) | 0 |"

    sleep_vals = stats.scheduler_sleeps
    if sleep_vals:
        sleep_summary = (
            f"min={min(sleep_vals):.1f}s, max={max(sleep_vals):.1f}s, "
            f"avg={sum(sleep_vals)/len(sleep_vals):.1f}s, n={len(sleep_vals)}"
        )
    else:
        sleep_summary = "no sleep samples recorded"

    wake_dist = _bucket_next_wake(stats.next_wake_samples)

    err_block = "\n".join(f"- {e}" for e in stats.errors) or "- (none)"
    warn_block = "\n".join(f"- {w}" for w in stats.warnings) or "- (none)"

    log_block = "\n".join(f"    {line}" for line in log_excerpt[-20:]) or "    (empty)"

    return f"""# Pilot Day 1 — Scheduler + next_wake (DRY_RUN)

Generated: {datetime.now().isoformat(timespec="seconds")}

## Configuration

| Variable | Value |
|----------|-------|
{chr(10).join(f"| `{k}` | `{v}` |" for k, v in env_summary.items())}

## Run summary

| Metric | Pilot (scheduler) | Baseline (5-min cron) |
|--------|-------------------|------------------------|
| Simulated session window | {sim_minutes} min | {sim_minutes} min |
| Trading cycles executed | {stats.cycles_run} | {baseline_cycles} (estimated) |
| Legacy DecisionEngine calls | {stats.legacy_engine_calls} | n/a |
| Arena buy() calls | {stats.arena_buy_calls} | — |
| Arena sell() calls | {stats.arena_sell_calls} | — |
| DRY_RUN decision rows | {stats.dry_run_executions} | — |

## Scheduler sleep (pilot)

{sleep_summary}

## next_wake_at distribution (agent_schedule)

{wake_dist}

## Wake events (ledger, by type)

| event_type | count |
|------------|-------|
{wake_lines}

## LLM calls (llm_calls table)

| component | count |
|-----------|-------|
{llm_lines}

## Decisions by action

| action | count |
|--------|-------|
{dec_lines}

## intent_action (from risk_payload)

| intent_action | count |
|---------------|-------|
{intent_lines}

## Errors

{err_block}

## Warnings

{warn_block}

## Log excerpt (last lines)

```
{log_block}
```

## Calibration notes (Stage 1)

- Pilot ran with cascade/theses/guardian/regime/budget **disabled**.
- Trading cycles: **{stats.cycles_run}** vs baseline cron estimate **{baseline_cycles}** over {sim_minutes} min.
- Scheduler sleeps recorded: **{len(sleep_vals)}** samples ({sleep_summary}).
- Legacy engine invocations: **{stats.legacy_engine_calls}** (expect 0 with agentic path).
- Suggested knobs for Day 2 review:
  - If cycles are too sparse: lower `SAFETY_MAX_SLEEP_MINUTES` (currently caps at 15m) or enable `next_wake_policy` persistence from ticker analyst.
  - If cycles are too frequent: raise `SCHEDULED_REVIEW_INTERVAL_MINUTES` or increase `min_sleep_minutes` in agent policies.
  - Keep `ENABLE_CASCADE_WAKE_HANDLING=false` until wake→targeted cycle latency is acceptable in logs.
- Stage 2 (cascade + LLM budget + theses/guardian/regime) only after sign-off on this report.
"""


def _bucket_next_wake(samples: list[str]) -> str:
    if not samples:
        return "- (no agent_schedule rows)"
    lines = []
    for s in samples[:20]:
        lines.append(f"- {s}")
    if len(samples) > 20:
        lines.append(f"- ... +{len(samples) - 20} more")
    return "\n".join(lines)
