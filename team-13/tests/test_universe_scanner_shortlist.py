from datetime import datetime, timezone

import config
from orchestration.universe_scanner import UniverseScanner


def test_shortlist_positive_news(tmp_path):
    scanner = UniverseScanner()
    news = {
        "SBER": {
            "ticker": "SBER",
            "signal": "POSITIVE",
            "confidence": 0.7,
            "weighted_sentiment": 0.5,
            "posts_count": 2,
            "max_importance": 0.8,
            "latest_post_at": datetime.now(timezone.utc).isoformat(),
        }
    }
    tech = {"SBER": {"technical_score": 75, "recommended_action": "BUY"}}
    state = {
        "cash_rub": 500_000,
        "equity_rub": 1_000_000,
        "positions": {},
        "prices": {"SBER": 250.0},
    }
    shortlist = scanner.build_buy_shortlist(
        ["SBER", "GAZP"], news, tech, state
    )
    assert any(p.ticker == "SBER" for p in shortlist)


def test_shortlist_excludes_kill_switch(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "KILL_SWITCH", True)
    scanner = UniverseScanner()
    shortlist = scanner.build_buy_shortlist(
        ["SBER"],
        {"SBER": {"ticker": "SBER", "signal": "POSITIVE", "confidence": 0.9}},
        {},
        {"cash_rub": 1e6, "equity_rub": 1e6, "positions": {}},
    )
    assert shortlist == []
    monkeypatch.setattr(config, "KILL_SWITCH", False)
