"""Tests for price entry defer tracking."""

from __future__ import annotations

import tempfile
from pathlib import Path

import config
from agents.schemas import TickerAgentDecision
from entry.price_defer_tracker import PriceDeferTracker
from storage.ledger import Ledger


def _ledger(tmp_path: Path) -> Ledger:
    db = tmp_path / "main_agent.sqlite3"
    return Ledger(str(db))


def test_increment_and_force_entry():
    with tempfile.TemporaryDirectory() as tmp:
        ledger = _ledger(Path(tmp))
        tracker = PriceDeferTracker(ledger)
        secid = "SBER"
        decision = TickerAgentDecision(
            secid=secid,
            action="WATCH",
            thesis="wait for 320",
            entry_side="LONG",
            preferred_entry_price=320.0,
            entry_price_rationale="support",
        )
        tracker.upsert_from_decision(decision, cycle_id="c1")
        for i in range(config.MAX_PRICE_ENTRY_DEFERS):
            tracker.increment_on_price_wake(secid, cycle_id=f"c{i}", intended_action="BUY")
        ctx = tracker.build_context(secid)
        assert ctx.defer_count == config.MAX_PRICE_ENTRY_DEFERS
        assert ctx.remaining == 0
        assert ctx.force_entry_required is True
        tracker.reset_on_trade(secid)
        assert tracker.get(secid) is None


def test_reset_on_new_price_hypothesis():
    with tempfile.TemporaryDirectory() as tmp:
        ledger = _ledger(Path(tmp))
        tracker = PriceDeferTracker(ledger)
        tracker.upsert_from_decision(
            TickerAgentDecision(
                secid="GAZP",
                action="WATCH",
                entry_side="LONG",
                preferred_entry_price=119.0,
            ),
            cycle_id="c1",
        )
        tracker.increment_on_price_wake("GAZP", intended_action="BUY")
        tracker.upsert_from_decision(
            TickerAgentDecision(
                secid="GAZP",
                action="WATCH",
                entry_side="LONG",
                preferred_entry_price=125.0,
            ),
            cycle_id="c2",
        )
        row = tracker.get("GAZP")
        assert row is not None
        assert int(row["defer_count"]) == 0
