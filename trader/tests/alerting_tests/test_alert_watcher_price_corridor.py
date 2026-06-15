"""Price corridor wake event tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from alerting.alert_watcher import AlertWatcher
from alerting.schemas import PlannedAlert
from alerting.store import AlertStore
from alerting.wake_event_bus import WakeEventBus
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


@pytest.fixture
def alert_db(tmp_path, monkeypatch):
    db = str(tmp_path / "test.sqlite3")
    monkeypatch.setattr("config.LEDGER_DB_PATH", db)
    Ledger(db)
    return db


def test_price_in_corridor_creates_wake_event(alert_db):
    store = AlertStore(alert_db)
    bus = WakeEventBus(alert_db)
    now = datetime.now(MSK)
    store.replace_alerts_for_secid(
        "SBER",
        [
            PlannedAlert(
                alert_type="BUY_PULLBACK_ZONE",
                direction="BUY_WATCH",
                price_from=299.0,
                price_to=303.0,
                priority="HIGH",
                ttl_minutes=60,
                reason="test corridor",
            )
        ],
    )
    watcher = AlertWatcher(store=store, bus=bus, market=None, tech=None, news=None)
    watcher._fetch_prices = lambda secids: {"SBER": 301.0}  # type: ignore[method-assign]
    watcher.tech = type("T", (), {"get_features_batch": lambda *a, **k: {}})()

    alert = store.get_active_alerts("SBER")[0]
    triggered, reason, etype = watcher._evaluate_alert(
        alert, 301.0, {}, {}
    )
    assert triggered is True
    assert etype == "PRICE_ALERT_TRIGGERED"
    eid = bus.create_event(etype, secid="SBER", priority="HIGH", payload={"reason": reason})
    assert eid is not None
    assert bus.count_pending() == 1


def test_short_watch_price_zone_triggers(alert_db):
    store = AlertStore(alert_db)
    bus = WakeEventBus(alert_db)
    store.replace_alerts_for_secid(
        "LKOH",
        [
            PlannedAlert(
                alert_type="SHORT_WATCH",
                direction="SHORT_WATCH",
                price_from=5140.0,
                price_to=5155.0,
                priority="MEDIUM",
                ttl_minutes=60,
                reason="short entry zone",
            )
        ],
    )
    watcher = AlertWatcher(store=store, bus=bus, market=None, tech=None, news=None)
    alert = store.get_active_alerts("LKOH")[0]
    triggered, reason, etype = watcher._evaluate_alert(alert, 5150.0, {}, {})
    assert triggered is True
    assert etype == "PRICE_ALERT_TRIGGERED"
    assert "5150" in reason
