import json
from datetime import datetime, timedelta, timezone

import config
from storage.agent_tables import AgentTables
from thesis.thesis_guard import ThesisGuard

MSK = timezone(timedelta(hours=3))


def test_thesis_expired_creates_wake(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENABLE_THESIS_GUARD", True)
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "t.sqlite3"))
    from storage.ledger import Ledger

    Ledger(str(tmp_path / "t.sqlite3"))
    tables = AgentTables()
    past = (datetime.now(MSK) - timedelta(hours=2)).isoformat()
    valid_until = (datetime.now(MSK) - timedelta(minutes=1)).isoformat()
    with tables._connect() as conn:
        conn.execute(
            """
            INSERT INTO agent_theses (
                thesis_id, secid, side, narrative,
                confidence_initial, confidence_current,
                invalidation_conditions_json, confirmation_conditions_json,
                created_at, valid_until, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')
            """,
            (
                "th1",
                "SBER",
                "LONG_BIAS",
                "test",
                0.8,
                0.8,
                "[]",
                "[]",
                past,
                valid_until,
            ),
        )
    guard = ThesisGuard(tables=tables)
    wakes = guard.run_checks(features_by_secid={"SBER": {}}, prices={"SBER": 250.0})
    assert wakes >= 1
    row = tables.get_active_thesis("SBER")
    assert row is None or row["status"] != "active"
