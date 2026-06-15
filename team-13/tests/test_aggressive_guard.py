from datetime import datetime, timezone, timedelta

import config
from risk.aggressive_guard import AggressiveGuard
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


def test_daily_drawdown_triggers_block(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config, "AGGRESSIVE_AUTO_KILL_DRAWDOWN", True)
    monkeypatch.setattr(config, "HARD_DAILY_DRAWDOWN_PCT", 2.5)
    monkeypatch.setattr(config, "INITIAL_CAPITAL", 1_000_000)
    g = AggressiveGuard(Ledger(str(tmp_path / "t.sqlite3")))
    g.ledger.set_bot_state("day_start_date", datetime.now(MSK).date().isoformat())
    g.ledger.set_bot_state("day_start_equity", "1000000")
    block = g.check_entry_block(
        "SBER", "BUY", {"equity_rub": 970_000}, momentum_confirmed=False
    )
    assert block is not None
    assert "drawdown" in block.reason.lower() or "KILL" in block.reason


def test_loss_streak_cooldown(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEDGER_DB_PATH", str(tmp_path / "t2.sqlite3"))
    monkeypatch.setattr(config, "LOSS_STREAK_COOLDOWN_COUNT", 3)
    monkeypatch.setattr(config, "ENABLE_AGGRESSIVE_INTRADAY", True)
    g = AggressiveGuard(Ledger(str(tmp_path / "t2.sqlite3")))
    for _ in range(3):
        g.record_trade_outcome(-1000, won=False)
    assert g.ledger.get_bot_state("bot_cooldown_until")
