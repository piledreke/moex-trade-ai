from alerting.alert_watcher import AlertWatcher
from alerting.schemas import ActiveAlertRecord, AlertIntentBrief


def _cover_alert(**kwargs) -> ActiveAlertRecord:
    base = dict(
        alert_id="cp1",
        secid="SBER",
        alert_type="COVER_PRESSURE",
        direction="S",
        priority="HIGH",
        reason="test",
        expires_at="2099-01-01T00:00:00+03:00",
    )
    base.update(kwargs)
    return ActiveAlertRecord(**base)


def test_cover_pressure_triggers_with_short_direction():
    watcher = AlertWatcher()
    alert = _cover_alert(intent_json=None)
    features = {
        "distance_to_vwap_pct": 0.5,
        "return_1_bar": 0.01,
        "buy_volume_ratio": 0.6,
    }
    triggered, reason, etype = watcher._evaluate_alert(alert, 260.0, features, {})
    assert triggered
    assert "cover pressure" in reason.lower()
    assert etype == "POSITION_RISK_TRIGGERED"


def test_cover_pressure_skips_without_short_context():
    watcher = AlertWatcher()
    alert = _cover_alert(
        direction="RECHECK",
        intent_json=AlertIntentBrief(intended_action="WATCH"),
    )
    features = {"distance_to_vwap_pct": 0.5, "return_1_bar": 0.01}
    triggered, _, _ = watcher._evaluate_alert(alert, 260.0, features, {})
    assert not triggered
