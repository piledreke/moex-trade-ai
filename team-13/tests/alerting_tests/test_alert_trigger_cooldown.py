"""Alert trigger cooldown tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import config
from alerting.schemas import ActiveAlertRecord
from alerting.wake_event_bus import WakeEventBus
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


def test_wake_event_dedupe(tmp_path, monkeypatch):
    db = str(tmp_path / "test.sqlite3")
    monkeypatch.setattr("config.LEDGER_DB_PATH", db)
    monkeypatch.setattr(config, "ALERT_TRIGGER_COOLDOWN_MINUTES", 10)
    Ledger(db)
    bus = WakeEventBus(db)
    id1 = bus.create_event("PRICE_ALERT_TRIGGERED", secid="SBER", priority="MEDIUM")
    id2 = bus.create_event("PRICE_ALERT_TRIGGERED", secid="SBER", priority="MEDIUM")
    assert id1 is not None
    assert id2 is None


def test_alert_in_cooldown():
    from alerting.alert_watcher import AlertWatcher

    recent = (datetime.now(MSK) - timedelta(minutes=1)).isoformat()
    alert = ActiveAlertRecord(
        alert_id="x",
        secid="SBER",
        alert_type="BUY_PULLBACK_ZONE",
        direction="BUY_WATCH",
        priority="HIGH",
        reason="",
        created_at=recent,
        updated_at=recent,
        expires_at="2099-01-01T00:00:00+03:00",
        last_triggered_at=recent,
    )
    assert AlertWatcher._in_cooldown(alert) is True
