from datetime import datetime, timedelta, timezone

import config
from thesis.conviction_decay import ConvictionDecay

MSK = timezone(timedelta(hours=3))


def test_decay_lowers_confidence():
    decay = ConvictionDecay()
    created = (datetime.now(MSK) - timedelta(minutes=60)).isoformat()
    valid = (datetime.now(MSK) + timedelta(minutes=30)).isoformat()
    c = decay.decayed_confidence(0.9, created, valid)
    assert c < 0.9


def test_decay_threshold_returns_recheck_secids(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENABLE_CONVICTION_DECAY", True)
    monkeypatch.setattr(config, "THESIS_DECAY_REVIEW_THRESHOLD", 0.99)
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "d.sqlite3"))
    from storage.ledger import Ledger

    Ledger(str(tmp_path / "d.sqlite3"))
    tables = ConvictionDecay().tables
    past = (datetime.now(MSK) - timedelta(hours=1)).isoformat()
    valid = (datetime.now(MSK) + timedelta(minutes=30)).isoformat()
    with tables._connect() as conn:
        conn.execute(
            """
            INSERT INTO agent_theses (
                thesis_id, secid, side, narrative,
                confidence_initial, confidence_current,
                invalidation_conditions_json, confirmation_conditions_json,
                created_at, valid_until, status
            ) VALUES (?, ?, ?, ?, ?, ?, '[]', '[]', ?, ?, 'active')
            """,
            ("th2", "LKOH", "SHORT_BIAS", "bear", 0.9, 0.9, past, valid),
        )
    recheck = ConvictionDecay(tables).run_tick()
    assert "LKOH" in recheck
