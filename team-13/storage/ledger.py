"""SQLite audit ledger for decisions, orders, and snapshots."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import config


class Ledger:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or config.LEDGER_DB_PATH
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        mode = config.SQLITE_JOURNAL_MODE
        if mode not in ("WAL", "DELETE", "TRUNCATE", "MEMORY"):
            mode = "WAL"
        conn.execute(f"PRAGMA journal_mode={mode}")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    decision_id TEXT UNIQUE NOT NULL,
                    ts TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    action TEXT NOT NULL,
                    quantity INTEGER DEFAULT 0,
                    cash_rub REAL DEFAULT 0,
                    status TEXT NOT NULL,
                    news_payload_json TEXT,
                    tech_payload_json TEXT,
                    risk_payload_json TEXT,
                    llm_reasoning TEXT,
                    final_reason TEXT
                );
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    decision_id TEXT,
                    ts TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    side TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    response_json TEXT
                );
                CREATE TABLE IF NOT EXISTS portfolio_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    cash_rub REAL,
                    equity_rub REAL,
                    positions_json TEXT
                );
                CREATE TABLE IF NOT EXISTS service_health (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    service TEXT NOT NULL,
                    ok INTEGER NOT NULL,
                    payload_json TEXT
                );
                CREATE TABLE IF NOT EXISTS llm_prompts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    prompt_type TEXT,
                    prompt_text TEXT,
                    response_text TEXT
                );
                CREATE TABLE IF NOT EXISTS llm_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    component TEXT,
                    prompt_id TEXT,
                    prompt_version TEXT,
                    model TEXT,
                    input_hash TEXT,
                    request_json TEXT,
                    response_text TEXT,
                    parsed_json TEXT,
                    validation_status TEXT,
                    validation_error TEXT,
                    usage_json TEXT
                );
                CREATE TABLE IF NOT EXISTS scan_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    news_signal_json TEXT,
                    tech_recommendation_json TEXT,
                    buy_considered INTEGER DEFAULT 0,
                    exit_considered INTEGER DEFAULT 0,
                    composite_score REAL DEFAULT 0,
                    decision TEXT,
                    rejection_reason TEXT
                );
                CREATE TABLE IF NOT EXISTS agent_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    cycle_id TEXT NOT NULL,
                    agent TEXT NOT NULL,
                    ticker TEXT,
                    event_type TEXT,
                    level TEXT DEFAULT 'info',
                    message TEXT NOT NULL,
                    payload_json TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_agent_events_cycle
                    ON agent_events(cycle_id, id);
                CREATE TABLE IF NOT EXISTS agent_cycles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_id TEXT UNIQUE NOT NULL,
                    ts TEXT NOT NULL,
                    portfolio_state_json TEXT,
                    market_session_dossier_json TEXT,
                    final_decisions_json TEXT
                );
                CREATE TABLE IF NOT EXISTS ticker_agent_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_id TEXT NOT NULL,
                    secid TEXT NOT NULL,
                    dossier_json TEXT,
                    agent_decision_json TEXT,
                    validation_status TEXT,
                    raw_llm_output TEXT,
                    prompt_version TEXT,
                    model TEXT
                );
                CREATE TABLE IF NOT EXISTS portfolio_agent_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_id TEXT NOT NULL,
                    raw_decision_json TEXT,
                    validated_decision_json TEXT,
                    validation_status TEXT,
                    raw_llm_output TEXT
                );
                CREATE TABLE IF NOT EXISTS risk_validation (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_id TEXT NOT NULL,
                    intent_id TEXT,
                    secid TEXT,
                    action TEXT,
                    original_size_json TEXT,
                    adjusted_size_json TEXT,
                    status TEXT,
                    reason TEXT
                );
                CREATE TABLE IF NOT EXISTS active_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alert_id TEXT NOT NULL UNIQUE,
                    secid TEXT NOT NULL,
                    alert_type TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    price_from REAL,
                    price_to REAL,
                    trigger_above REAL,
                    trigger_below REAL,
                    condition_json TEXT,
                    priority TEXT NOT NULL,
                    reason TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    last_triggered_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_active_alerts_secid_status
                    ON active_alerts(secid, status);
                CREATE TABLE IF NOT EXISTS wake_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    secid TEXT,
                    priority TEXT NOT NULL,
                    payload_json TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    processed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_wake_events_status_ts
                    ON wake_events(status, ts);
                CREATE TABLE IF NOT EXISTS alert_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    alert_id TEXT,
                    secid TEXT,
                    event TEXT NOT NULL,
                    payload_json TEXT
                );
                CREATE TABLE IF NOT EXISTS mega_alert_buffer (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    secid TEXT NOT NULL,
                    alert_type TEXT NOT NULL,
                    bar_ts TEXT NOT NULL,
                    detected_at TEXT NOT NULL,
                    replan_epoch INTEGER NOT NULL DEFAULT 0,
                    tier TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    wake_event_id INTEGER,
                    payload_json TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS uq_mega_buf
                    ON mega_alert_buffer(secid, alert_type, bar_ts);
                CREATE INDEX IF NOT EXISTS idx_mega_buf_pending
                    ON mega_alert_buffer(secid, status, replan_epoch);
                CREATE TABLE IF NOT EXISTS alert_replan_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ticker_sticky_thesis (
                    secid TEXT PRIMARY KEY,
                    cycle_id TEXT,
                    updated_at TEXT NOT NULL,
                    thesis_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ticker_price_entry_defer (
                    secid TEXT PRIMARY KEY,
                    entry_side TEXT,
                    preferred_entry_price REAL,
                    defer_count INTEGER NOT NULL DEFAULT 0,
                    first_defer_at TEXT,
                    last_defer_at TEXT,
                    last_cycle_id TEXT
                );
                CREATE TABLE IF NOT EXISTS agent_state_checkpoint (
                    secid TEXT PRIMARY KEY,
                    last_update TEXT NOT NULL,
                    current_phase TEXT NOT NULL DEFAULT 'FLAT',
                    active_thesis_hash TEXT,
                    consecutive_wins INTEGER NOT NULL DEFAULT 0,
                    consecutive_losses INTEGER NOT NULL DEFAULT 0,
                    daily_allocated_budget REAL NOT NULL DEFAULT 0.0,
                    bracket_geometry_json TEXT
                );
                CREATE TABLE IF NOT EXISTS agent_schedule (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    schedule_key TEXT NOT NULL UNIQUE,
                    secid TEXT,
                    next_wake_at TEXT NOT NULL,
                    policy_json TEXT NOT NULL,
                    source_agent TEXT NOT NULL,
                    urgency_hint TEXT NOT NULL DEFAULT 'NORMAL',
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_schedule_wake
                    ON agent_schedule(next_wake_at);
                CREATE TABLE IF NOT EXISTS agent_theses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thesis_id TEXT UNIQUE NOT NULL,
                    secid TEXT NOT NULL,
                    side TEXT NOT NULL,
                    narrative TEXT NOT NULL,
                    confidence_initial REAL NOT NULL,
                    confidence_current REAL NOT NULL,
                    invalidation_conditions_json TEXT,
                    confirmation_conditions_json TEXT,
                    created_at TEXT NOT NULL,
                    valid_until TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    last_checked_at TEXT,
                    outcome TEXT,
                    related_position_id TEXT,
                    related_decision_id TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_agent_theses_secid_status
                    ON agent_theses(secid, status);
                CREATE TABLE IF NOT EXISTS position_guardians (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    position_id TEXT NOT NULL UNIQUE,
                    secid TEXT NOT NULL,
                    side TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    next_review_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_position_guardians_review
                    ON position_guardians(next_review_at);
                CREATE TABLE IF NOT EXISTS agent_short_term_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    secid TEXT,
                    agent_name TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    payload_json TEXT,
                    relevance_decay_minutes INTEGER NOT NULL DEFAULT 120
                );
                CREATE TABLE IF NOT EXISTS agent_long_term_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    secid TEXT,
                    lesson TEXT NOT NULL,
                    evidence_json TEXT,
                    created_by_agent TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS market_regime (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    regime TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    narrative TEXT,
                    implications_json TEXT,
                    valid_until TEXT NOT NULL,
                    policy_json TEXT
                );
                CREATE TABLE IF NOT EXISTS llm_usage_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    component TEXT NOT NULL,
                    model TEXT,
                    blocked INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_llm_usage_ts
                    ON llm_usage_log(ts);
                CREATE TABLE IF NOT EXISTS bot_risk_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ticker_entry_blocks (
                    secid TEXT NOT NULL,
                    block_date TEXT NOT NULL,
                    reason TEXT,
                    PRIMARY KEY (secid, block_date)
                );
                CREATE TABLE IF NOT EXISTS commission_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    side TEXT NOT NULL,
                    order_value_rub REAL NOT NULL,
                    commission_rub REAL NOT NULL,
                    cycle_id TEXT,
                    gross_pnl_rub REAL,
                    net_pnl_rub REAL
                );
                CREATE INDEX IF NOT EXISTS idx_commission_ledger_ts
                    ON commission_ledger(ts);
                CREATE INDEX IF NOT EXISTS idx_commission_ledger_ticker
                    ON commission_ledger(ticker, ts);
                """
            )
            self._migrate_commission_columns(conn)
            self._migrate_schema(conn)

    def _migrate_commission_columns(self, conn: sqlite3.Connection) -> None:
        """Idempotent ALTER for commission / net PnL columns."""
        migrations = [
            ("decisions", "expected_target_move_pct", "REAL"),
            ("decisions", "expected_stop_loss_pct", "REAL"),
            ("decisions", "expected_net_pnl_pct", "REAL"),
            ("decisions", "expected_commission_rub", "REAL"),
            ("orders", "order_value_rub", "REAL"),
            ("orders", "commission_paid_rub", "REAL"),
            ("orders", "net_executed_value_rub", "REAL"),
            ("orders", "gross_pnl_rub", "REAL"),
            ("orders", "net_pnl_rub", "REAL"),
            ("portfolio_snapshots", "daily_commission_paid_rub", "REAL"),
            ("portfolio_snapshots", "daily_commission_paid_pct", "REAL"),
            ("portfolio_snapshots", "daily_gross_pnl_rub", "REAL"),
            ("portfolio_snapshots", "daily_net_pnl_rub", "REAL"),
        ]
        for table, col, col_type in migrations:
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if col not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(active_alerts)")}
        if "intent_json" not in cols:
            conn.execute("ALTER TABLE active_alerts ADD COLUMN intent_json TEXT")

    def save_scan_result(
        self,
        ticker: str,
        news_signal: dict | None = None,
        tech_recommendation: dict | None = None,
        buy_considered: int = 0,
        exit_considered: int = 0,
        composite_score: float = 0.0,
        decision: str = "",
        rejection_reason: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO scan_results
                (ts, ticker, news_signal_json, tech_recommendation_json,
                 buy_considered, exit_considered, composite_score, decision, rejection_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(),
                    ticker.upper(),
                    json.dumps(news_signal or {}, ensure_ascii=False),
                    json.dumps(tech_recommendation or {}, ensure_ascii=False),
                    buy_considered,
                    exit_considered,
                    composite_score,
                    decision,
                    rejection_reason,
                ),
            )

    def recent_scan_results(self, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scan_results ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def scan_results_for_cycle(self, tickers: list[str]) -> list[dict]:
        """Latest scan row per ticker (most recent id)."""
        out: list[dict] = []
        with self._connect() as conn:
            for ticker in tickers:
                row = conn.execute(
                    """
                    SELECT * FROM scan_results
                    WHERE ticker = ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (ticker.upper(),),
                ).fetchone()
                if row:
                    out.append(dict(row))
        return out

    def save_decision(
        self,
        decision_id: str,
        ticker: str,
        action: str,
        quantity: int,
        cash_rub: float,
        status: str,
        news_payload: dict | None = None,
        tech_payload: dict | None = None,
        risk_payload: dict | None = None,
        llm_reasoning: str = "",
        final_reason: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO decisions
                (decision_id, ts, ticker, action, quantity, cash_rub, status,
                 news_payload_json, tech_payload_json, risk_payload_json,
                 llm_reasoning, final_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    datetime.now().isoformat(),
                    ticker,
                    action,
                    quantity,
                    cash_rub,
                    status,
                    json.dumps(news_payload or {}, ensure_ascii=False),
                    json.dumps(tech_payload or {}, ensure_ascii=False),
                    json.dumps(risk_payload or {}, ensure_ascii=False),
                    llm_reasoning,
                    final_reason,
                ),
            )

    def save_order(
        self,
        decision_id: str,
        ticker: str,
        side: str,
        quantity: int,
        response: dict,
        *,
        order_value_rub: float | None = None,
        commission_paid_rub: float | None = None,
        net_executed_value_rub: float | None = None,
        gross_pnl_rub: float | None = None,
        net_pnl_rub: float | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO orders (
                    decision_id, ts, ticker, side, quantity, response_json,
                    order_value_rub, commission_paid_rub, net_executed_value_rub,
                    gross_pnl_rub, net_pnl_rub
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    datetime.now().isoformat(),
                    ticker,
                    side,
                    quantity,
                    json.dumps(response, ensure_ascii=False),
                    order_value_rub,
                    commission_paid_rub,
                    net_executed_value_rub,
                    gross_pnl_rub,
                    net_pnl_rub,
                ),
            )

    def save_portfolio_snapshot(
        self,
        cash_rub: float,
        equity_rub: float,
        positions: dict,
        *,
        daily_commission_paid_rub: float | None = None,
        daily_commission_paid_pct: float | None = None,
        daily_gross_pnl_rub: float | None = None,
        daily_net_pnl_rub: float | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO portfolio_snapshots (
                    ts, cash_rub, equity_rub, positions_json,
                    daily_commission_paid_rub, daily_commission_paid_pct,
                    daily_gross_pnl_rub, daily_net_pnl_rub
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(),
                    cash_rub,
                    equity_rub,
                    json.dumps(positions, ensure_ascii=False),
                    daily_commission_paid_rub,
                    daily_commission_paid_pct,
                    daily_gross_pnl_rub,
                    daily_net_pnl_rub,
                ),
            )

    def save_service_health(self, service: str, ok: bool, payload: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO service_health (ts, service, ok, payload_json)
                VALUES (?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(),
                    service,
                    1 if ok else 0,
                    json.dumps(payload, ensure_ascii=False),
                ),
            )

    def count_trades_today(self) -> int:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM orders WHERE ts LIKE ?",
                (f"{today}%",),
            ).fetchone()
            return int(row["c"]) if row else 0

    def count_buys_today(self) -> int:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS c FROM orders
                WHERE ts LIKE ? AND UPPER(side) = 'BUY'
                """,
                (f"{today}%",),
            ).fetchone()
            return int(row["c"]) if row else 0

    def count_ticker_trades_today(self, ticker: str) -> int:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS c FROM orders
                WHERE ticker = ? AND ts LIKE ?
                """,
                (ticker.upper(), f"{today}%"),
            ).fetchone()
            return int(row["c"]) if row else 0

    def last_trade_ts(self, ticker: str, side: str) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT ts FROM orders
                WHERE ticker = ? AND side = ?
                ORDER BY id DESC LIMIT 1
                """,
                (ticker.upper(), side),
            ).fetchone()
            return row["ts"] if row else None

    def recent_decisions(self, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM decisions ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def save_agent_event(
        self,
        cycle_id: str,
        agent: str,
        message: str,
        ticker: str = "",
        event_type: str = "info",
        level: str = "info",
        payload: dict | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_events
                (ts, cycle_id, agent, ticker, event_type, level, message, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(),
                    cycle_id,
                    agent,
                    ticker or "",
                    event_type,
                    level,
                    message,
                    json.dumps(payload or {}, ensure_ascii=False),
                ),
            )

    def save_llm_prompt(
        self,
        prompt_type: str,
        prompt_text: str,
        response_text: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO llm_prompts (ts, prompt_type, prompt_text, response_text)
                VALUES (?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(),
                    prompt_type,
                    prompt_text,
                    response_text,
                ),
            )

    def save_llm_call(self, record: object) -> None:
        """Persist unified LLM audit record (no API keys)."""
        from prompt_framework.logging import LLMCallRecord

        if not isinstance(record, LLMCallRecord):
            return
        rec = record.truncated()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO llm_calls
                (ts, component, prompt_id, prompt_version, model, input_hash,
                 request_json, response_text, parsed_json, validation_status,
                 validation_error, usage_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.ts,
                    rec.component,
                    rec.prompt_id,
                    rec.prompt_version,
                    rec.model,
                    rec.input_hash,
                    rec.request_json,
                    rec.response_text,
                    rec.parsed_json,
                    rec.validation_status,
                    rec.validation_error,
                    rec.usage_json,
                ),
            )

    def recent_llm_calls(self, limit: int = 20) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM llm_calls ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def recent_agent_events(self, limit: int = 200) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def recent_agent_cycles(self, limit: int = 15) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT cycle_id FROM agent_events
                GROUP BY cycle_id
                ORDER BY MAX(id) DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [r["cycle_id"] for r in rows]

    def agent_events_for_cycle(self, cycle_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_events
                WHERE cycle_id = ?
                ORDER BY id ASC
                """,
                (cycle_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def recent_llm_prompts(self, limit: int = 10) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM llm_prompts ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def recent_rejected(self, limit: int = 30) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM decisions
                WHERE status IN ('rejected', 'failed')
                ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def start_agent_cycle(self, portfolio_state: dict) -> str:
        cycle_id = datetime.now().isoformat() + "-" + str(id(portfolio_state))[-6:]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_cycles (cycle_id, ts, portfolio_state_json)
                VALUES (?, ?, ?)
                """,
                (
                    cycle_id,
                    datetime.now().isoformat(),
                    json.dumps(portfolio_state, ensure_ascii=False, default=str),
                ),
            )
        return cycle_id

    def save_ticker_agent_decision(
        self,
        cycle_id: str,
        secid: str,
        dossier_json: dict,
        agent_decision_json: dict,
        validation_status: str,
        raw_llm_output: str = "",
        prompt_version: str = "",
        model: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ticker_agent_decisions
                (cycle_id, secid, dossier_json, agent_decision_json, validation_status,
                 raw_llm_output, prompt_version, model)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    secid.upper(),
                    json.dumps(dossier_json, ensure_ascii=False, default=str),
                    json.dumps(agent_decision_json, ensure_ascii=False, default=str),
                    validation_status,
                    raw_llm_output,
                    prompt_version,
                    model,
                ),
            )

    def save_portfolio_agent_decision(
        self,
        cycle_id: str,
        raw_decision_json: dict,
        validated_decision_json: dict,
        validation_status: str,
        raw_llm_output: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO portfolio_agent_decisions
                (cycle_id, raw_decision_json, validated_decision_json, validation_status, raw_llm_output)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    json.dumps(raw_decision_json, ensure_ascii=False, default=str),
                    json.dumps(validated_decision_json, ensure_ascii=False, default=str),
                    validation_status,
                    raw_llm_output,
                ),
            )

    def save_risk_validation(
        self,
        cycle_id: str,
        intent_id: str,
        secid: str,
        action: str,
        original_size_json: dict,
        adjusted_size_json: dict,
        status: str,
        reason: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO risk_validation
                (cycle_id, intent_id, secid, action, original_size_json, adjusted_size_json, status, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    intent_id,
                    secid.upper(),
                    action,
                    json.dumps(original_size_json, ensure_ascii=False),
                    json.dumps(adjusted_size_json, ensure_ascii=False),
                    status,
                    reason,
                ),
            )

    def finish_agent_cycle(
        self,
        cycle_id: str,
        market_session_dossier_json: dict,
        final_decisions_json: list[dict],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE agent_cycles
                SET market_session_dossier_json = ?, final_decisions_json = ?
                WHERE cycle_id = ?
                """,
                (
                    json.dumps(market_session_dossier_json, ensure_ascii=False, default=str),
                    json.dumps(final_decisions_json, ensure_ascii=False, default=str),
                    cycle_id,
                ),
            )

    def recent_orders(self, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT o.*, d.action AS decision_action, d.status AS decision_status
                FROM orders o
                LEFT JOIN decisions d ON d.decision_id = o.decision_id
                ORDER BY o.id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_sticky_thesis(
        self,
        secid: str,
        thesis_json: dict,
        *,
        cycle_id: str | None = None,
    ) -> None:
        secid = secid.upper()
        now = datetime.now().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ticker_sticky_thesis (secid, cycle_id, updated_at, thesis_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(secid) DO UPDATE SET
                    cycle_id=excluded.cycle_id,
                    updated_at=excluded.updated_at,
                    thesis_json=excluded.thesis_json
                """,
                (
                    secid,
                    cycle_id,
                    now,
                    json.dumps(thesis_json, ensure_ascii=False, default=str),
                ),
            )

    def get_sticky_thesis(self, secid: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT thesis_json FROM ticker_sticky_thesis WHERE secid=?",
                (secid.upper(),),
            ).fetchone()
        if not row:
            return None
        try:
            return json.loads(row["thesis_json"] or "{}")
        except json.JSONDecodeError:
            return None

    def get_price_entry_defer(self, secid: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT secid, entry_side, preferred_entry_price, defer_count,
                       first_defer_at, last_defer_at, last_cycle_id
                FROM ticker_price_entry_defer WHERE secid=?
                """,
                (secid.upper(),),
            ).fetchone()
        return dict(row) if row else None

    def upsert_price_entry_defer(
        self,
        secid: str,
        *,
        entry_side: str | None = None,
        preferred_entry_price: float | None = None,
        defer_count: int | None = None,
        first_defer_at: str | None = None,
        last_defer_at: str | None = None,
        last_cycle_id: str | None = None,
    ) -> None:
        secid = secid.upper()
        now = datetime.now().isoformat()
        existing = self.get_price_entry_defer(secid)
        with self._connect() as conn:
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO ticker_price_entry_defer (
                        secid, entry_side, preferred_entry_price, defer_count,
                        first_defer_at, last_defer_at, last_cycle_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        secid,
                        entry_side,
                        preferred_entry_price,
                        defer_count if defer_count is not None else 0,
                        first_defer_at or now,
                        last_defer_at or now,
                        last_cycle_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE ticker_price_entry_defer SET
                        entry_side=COALESCE(?, entry_side),
                        preferred_entry_price=COALESCE(?, preferred_entry_price),
                        defer_count=COALESCE(?, defer_count),
                        first_defer_at=COALESCE(?, first_defer_at),
                        last_defer_at=COALESCE(?, last_defer_at),
                        last_cycle_id=COALESCE(?, last_cycle_id)
                    WHERE secid=?
                    """,
                    (
                        entry_side,
                        preferred_entry_price,
                        defer_count,
                        first_defer_at,
                        last_defer_at,
                        last_cycle_id,
                        secid,
                    ),
                )

    def reset_price_entry_defer(self, secid: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM ticker_price_entry_defer WHERE secid=?",
                (secid.upper(),),
            )

    def get_agent_state_checkpoint(self, secid: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_state_checkpoint WHERE secid=?",
                (secid.upper(),),
            ).fetchone()
        return dict(row) if row else None

    def upsert_agent_state_checkpoint(
        self,
        secid: str,
        *,
        current_phase: str,
        active_thesis_hash: str | None = None,
        consecutive_wins: int | None = None,
        consecutive_losses: int | None = None,
        daily_allocated_budget: float | None = None,
        bracket_geometry_json: str | None = None,
    ) -> None:
        secid = secid.upper()
        now = datetime.now(timezone(timedelta(hours=3))).isoformat()
        existing = self.get_agent_state_checkpoint(secid) or {}
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_state_checkpoint (
                    secid, last_update, current_phase, active_thesis_hash,
                    consecutive_wins, consecutive_losses, daily_allocated_budget,
                    bracket_geometry_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(secid) DO UPDATE SET
                    last_update=excluded.last_update,
                    current_phase=excluded.current_phase,
                    active_thesis_hash=COALESCE(excluded.active_thesis_hash, agent_state_checkpoint.active_thesis_hash),
                    consecutive_wins=excluded.consecutive_wins,
                    consecutive_losses=excluded.consecutive_losses,
                    daily_allocated_budget=excluded.daily_allocated_budget,
                    bracket_geometry_json=COALESCE(excluded.bracket_geometry_json, agent_state_checkpoint.bracket_geometry_json)
                """,
                (
                    secid,
                    now,
                    current_phase,
                    active_thesis_hash if active_thesis_hash is not None else existing.get("active_thesis_hash"),
                    consecutive_wins if consecutive_wins is not None else int(existing.get("consecutive_wins") or 0),
                    consecutive_losses if consecutive_losses is not None else int(existing.get("consecutive_losses") or 0),
                    daily_allocated_budget if daily_allocated_budget is not None else float(existing.get("daily_allocated_budget") or 0),
                    bracket_geometry_json if bracket_geometry_json is not None else existing.get("bracket_geometry_json"),
                ),
            )

    def get_bot_state(self, key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM bot_risk_state WHERE key=?", (key,)
            ).fetchone()
        return row["value"] if row else None

    def set_bot_state(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO bot_risk_state (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (key, value),
            )

    def block_ticker_entry_until_tomorrow(self, secid: str, reason: str = "") -> None:
        secid = secid.upper()
        today = datetime.now().date().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ticker_entry_blocks (secid, block_date, reason)
                VALUES (?, ?, ?)
                ON CONFLICT(secid, block_date) DO UPDATE SET reason=excluded.reason
                """,
                (secid, today, reason),
            )

    def is_ticker_entry_blocked(self, secid: str) -> bool:
        secid = secid.upper()
        today = datetime.now().date().isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM ticker_entry_blocks WHERE secid=? AND block_date=?",
                (secid, today),
            ).fetchone()
        return row is not None

    def record_closed_side(self, secid: str, side: str) -> None:
        self.set_bot_state(
            f"last_close_side_{secid.upper()}",
            datetime.now().isoformat(),
        )
        self.set_bot_state(f"last_close_side_name_{secid.upper()}", side)
