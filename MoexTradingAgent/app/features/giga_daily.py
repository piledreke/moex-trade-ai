"""Daily giga feature aggregation."""

from __future__ import annotations

from typing import Dict

from app.storage.repository import Repository


class GigaDailyAggregator:
    def __init__(self, repo: Repository):
        self.repo = repo

    def aggregate_for_universe(self, universe: list[str]) -> Dict[str, int]:
        return {secid.upper(): 0 for secid in universe}
