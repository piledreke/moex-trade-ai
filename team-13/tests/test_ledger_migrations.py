import sqlite3

from storage.ledger import Ledger


def test_agent_tables_exist(tmp_path):
    db = tmp_path / "agent.sqlite3"
    Ledger(str(db))
    conn = sqlite3.connect(db)
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    conn.close()
    for name in (
        "agent_schedule",
        "agent_theses",
        "position_guardians",
        "agent_short_term_memory",
        "agent_long_term_memory",
        "agent_state_checkpoint",
        "market_regime",
        "llm_usage_log",
    ):
        assert name in tables
