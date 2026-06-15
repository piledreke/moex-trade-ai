import config
from memory.journal import AgentJournal
from storage.agent_tables import AgentTables


def test_journal_write_and_read(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENABLE_AGENT_JOURNAL", True)
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "j.sqlite3"))
    from storage.ledger import Ledger

    Ledger(str(tmp_path / "j.sqlite3"))
    journal = AgentJournal()
    from agents.schemas import TickerAgentDecision

    journal.record_ticker_decision(
        TickerAgentDecision(secid="SBER", action="HOLD", thesis="wait")
    )
    compact = journal.read_compact("SBER")
    assert compact is not None
    assert len(compact.recent_decisions) >= 1


def test_short_term_cap(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENABLE_AGENT_JOURNAL", True)
    monkeypatch.setattr(config, "JOURNAL_SHORT_TERM_MAX_PER_SECID", 3)
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "j2.sqlite3"))
    from storage.ledger import Ledger
    from agents.schemas import TickerAgentDecision

    Ledger(str(tmp_path / "j2.sqlite3"))
    journal = AgentJournal()
    for i in range(10):
        journal.record_ticker_decision(
            TickerAgentDecision(secid="VTBR", action="WATCH", thesis=f"n{i}")
        )
    journal.compact_if_needed("VTBR")
    with AgentTables()._connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) FROM agent_short_term_memory WHERE secid='VTBR'"
        ).fetchone()[0]
    assert n <= 3
