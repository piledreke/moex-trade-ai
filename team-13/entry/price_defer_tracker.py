"""Track price-wake deferrals before mandatory entry (prompt-enforced at limit)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import config
from agents.schemas import EntryDeferContext, EntrySide, TickerAgentDecision
from alerting.intent_brief import parse_intent_brief
from alerting.schemas import AlertIntentBrief
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


class PriceDeferTracker:
    def __init__(self, ledger: Ledger | None = None):
        self.ledger = ledger or Ledger(config.LEDGER_DB_PATH)

    @property
    def max_defers(self) -> int:
        return max(1, int(config.MAX_PRICE_ENTRY_DEFERS))

    def get(self, secid: str) -> dict[str, Any] | None:
        return self.ledger.get_price_entry_defer(secid)

    def remaining_defers(self, secid: str) -> int:
        row = self.get(secid)
        if not row:
            return self.max_defers
        used = int(row.get("defer_count") or 0)
        return max(0, self.max_defers - used)

    def force_entry_required(self, secid: str) -> bool:
        row = self.get(secid)
        if not row:
            return False
        return int(row.get("defer_count") or 0) >= self.max_defers

    def build_context(
        self,
        secid: str,
        *,
        sticky: AlertIntentBrief | dict | None = None,
    ) -> EntryDeferContext:
        row = self.get(secid) or {}
        sticky_brief = sticky
        if isinstance(sticky, dict):
            sticky_brief = parse_intent_brief(sticky)
        defer_count = int(row.get("defer_count") or 0)
        pref = row.get("preferred_entry_price")
        side = row.get("entry_side")
        if sticky_brief:
            if getattr(sticky_brief, "preferred_entry_price", None) is not None:
                pref = sticky_brief.preferred_entry_price
            if getattr(sticky_brief, "entry_side", None):
                side = sticky_brief.entry_side
        remaining = max(0, self.max_defers - defer_count)
        return EntryDeferContext(
            defer_count=defer_count,
            max_defers=self.max_defers,
            remaining=remaining,
            preferred_entry_price=float(pref) if pref is not None else None,
            entry_side=side if side in ("LONG", "SHORT") else None,
            force_entry_required=defer_count >= self.max_defers,
        )

    def upsert_from_decision(
        self,
        decision: TickerAgentDecision,
        *,
        cycle_id: str | None = None,
    ) -> None:
        secid = decision.secid.upper()
        entry_side = decision.entry_side
        if not entry_side and decision.action in ("BUY", "ADD"):
            entry_side = "LONG"
        elif not entry_side and decision.action in ("SHORT", "ADD_SHORT"):
            entry_side = "SHORT"

        if decision.preferred_entry_price is None or not entry_side:
            return

        existing = self.get(secid)
        reset_count = False
        if existing:
            old_side = existing.get("entry_side")
            old_price = existing.get("preferred_entry_price")
            if old_side != entry_side:
                reset_count = True
            elif old_price is not None and abs(float(old_price) - float(decision.preferred_entry_price)) > 0.01:
                reset_count = True

        if decision.action in ("BUY", "SHORT", "ADD", "ADD_SHORT"):
            self.ledger.reset_price_entry_defer(secid)
            return

        defer_count = 0 if reset_count else int((existing or {}).get("defer_count") or 0)
        self.ledger.upsert_price_entry_defer(
            secid,
            entry_side=entry_side,
            preferred_entry_price=float(decision.preferred_entry_price),
            defer_count=defer_count,
            last_cycle_id=cycle_id,
        )

    def increment_on_price_wake(
        self,
        secid: str,
        *,
        cycle_id: str | None = None,
        intended_action: str | None = None,
    ) -> int:
        if intended_action not in ("BUY", "SHORT"):
            return 0
        secid = secid.upper()
        existing = self.get(secid) or {}
        now = datetime.now(MSK).isoformat()
        new_count = int(existing.get("defer_count") or 0) + 1
        self.ledger.upsert_price_entry_defer(
            secid,
            entry_side=existing.get("entry_side"),
            preferred_entry_price=existing.get("preferred_entry_price"),
            defer_count=new_count,
            first_defer_at=existing.get("first_defer_at") or now,
            last_defer_at=now,
            last_cycle_id=cycle_id,
        )
        return new_count

    def reset_on_trade(self, secid: str) -> None:
        self.ledger.reset_price_entry_defer(secid.upper())

    def record_cycle_outcomes(
        self,
        *,
        cycle_id: str,
        wake_payload_by_secid: dict[str, dict],
        ticker_decisions: list[TickerAgentDecision],
        traded_secids: set[str],
    ) -> None:
        """Update defer counters after an agent cycle completes."""
        decision_by_secid = {d.secid.upper(): d for d in ticker_decisions}
        for secid, payload in wake_payload_by_secid.items():
            secid_u = secid.upper()
            if payload.get("event_type") != "PRICE_ALERT_TRIGGERED":
                continue
            if secid_u in traded_secids:
                self.reset_on_trade(secid_u)
                continue
            intent = parse_intent_brief(payload.get("alert_intent"))
            sticky = parse_intent_brief(payload.get("sticky_thesis"))
            intended = None
            if intent:
                intended = intent.intended_action
            elif sticky:
                intended = sticky.intended_action
            if intended not in ("BUY", "SHORT"):
                decision = decision_by_secid.get(secid_u)
                if decision and decision.action in ("WATCH", "HOLD") and decision.preferred_entry_price:
                    intended = "BUY" if (decision.entry_side or "LONG") == "LONG" else "SHORT"
            if intended in ("BUY", "SHORT"):
                self.increment_on_price_wake(secid_u, cycle_id=cycle_id, intended_action=intended)

        for secid_u in traded_secids:
            self.reset_on_trade(secid_u)

        for decision in ticker_decisions:
            self.upsert_from_decision(decision, cycle_id=cycle_id)
