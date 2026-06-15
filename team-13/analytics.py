"""Cycle analytics reporting."""

from __future__ import annotations

from logger_setup import log
from storage.ledger import Ledger


class Analytics:
    def __init__(self, ledger: Ledger | None = None):
        self.ledger = ledger or Ledger()

    def print_report(self, prices: dict[str, float] | None = None) -> None:
        trades_today = self.ledger.count_trades_today()
        recent = self.ledger.recent_llm_calls(limit=5)
        log.info(
            f"Analytics: trades_today={trades_today} "
            f"llm_calls_recent={len(recent)} "
            f"priced_tickers={len(prices or {})}"
        )
