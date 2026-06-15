# Must run before any team-13 import that loads logger_setup (avoids polluting logs/moextrade.log).
import os

os.environ.setdefault("MOEXTRADE_DISABLE_FILE_LOG", "1")

import sys
from pathlib import Path

import pytest

_TRADER_ROOT = Path(__file__).resolve().parents[1]
_PROJECT_ROOT = _TRADER_ROOT.parent
_SHARED_ROOT = _PROJECT_ROOT / "shared"
sys.path.insert(0, str(_TRADER_ROOT))
if _SHARED_ROOT.is_dir():
    sys.path.insert(0, str(_SHARED_ROOT))
    os.environ.setdefault(
        "PROMPT_REGISTRY_PATH",
        str(_SHARED_ROOT / "prompt_framework" / "prompts"),
    )

os.environ.setdefault("ARENA_TOKEN", "test-token")
os.environ.setdefault("POLZA_API_KEY", "test-key")
os.environ.setdefault("DRY_RUN", "true")
os.environ.setdefault("LEDGER_DB_PATH", "data/test_ledger.sqlite3")
os.environ.setdefault("MARKET_SCHEDULE_ENABLED", "false")
os.environ.setdefault("MIN_ORDER_CASH_RUB", "100000")
os.environ.setdefault("MAX_SINGLE_ORDER_CASH_RUB", "0")
os.environ.setdefault("MAX_SINGLE_ORDER_PCT", "0.12")
os.environ.setdefault("ENABLE_AGGRESSIVE_INTRADAY", "false")
os.environ.setdefault("SOFT_DAILY_TRADE_LIMIT", "50")
os.environ.setdefault("HARD_DAILY_TRADE_LIMIT", "60")
os.environ.setdefault("RESERVED_EXIT_TRADES", "10")
os.environ.setdefault("SAME_TICKER_MAX_TRADES_PER_DAY", "6")
os.environ.setdefault("MARKET_REGIME_USE_LLM", "false")



@pytest.fixture
def tmp_ledger(tmp_path, monkeypatch):
    import config

    db = str(tmp_path / "test.sqlite3")
    monkeypatch.setattr(config, "LEDGER_DB_PATH", db)
    from storage.ledger import Ledger

    return Ledger(db)
