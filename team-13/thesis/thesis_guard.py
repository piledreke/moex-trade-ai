"""Non-LLM thesis invalidation and confirmation checks."""

from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from typing import Any

import config
from agents.contracts import ConfirmationCondition, InvalidationCondition
from alerting.wake_event_bus import WakeEventBus
from scheduling.wake_condition_eval import evaluate_wake_condition
from storage.agent_tables import AgentTables

MSK = timezone(timedelta(hours=3))


class ThesisGuard:
    def __init__(
        self,
        tables: AgentTables | None = None,
        wake_bus: WakeEventBus | None = None,
    ):
        self.tables = tables or AgentTables()
        self.wake_bus = wake_bus or WakeEventBus()

    def run_checks(
        self,
        *,
        features_by_secid: dict[str, dict[str, Any]],
        prices: dict[str, float],
    ) -> int:
        if not config.ENABLE_THESIS_GUARD:
            return 0
        wakes = 0
        now = datetime.now(MSK)
        for row in self.tables.list_active_theses():
            secid = row["secid"]
            try:
                valid_until = datetime.fromisoformat(row["valid_until"])
                if valid_until.tzinfo is None:
                    valid_until = valid_until.replace(tzinfo=MSK)
            except ValueError:
                valid_until = now

            if now >= valid_until:
                self.tables.update_thesis_status(row["thesis_id"], "expired", outcome="expired")
                self.wake_bus.create_event(
                    "SCHEDULED_REVIEW",
                    secid=secid,
                    priority="MEDIUM",
                    payload={"reason": "thesis expired", "thesis_id": row["thesis_id"]},
                )
                wakes += 1
                continue

            inv_list = json.loads(row.get("invalidation_conditions_json") or "[]")
            feats = features_by_secid.get(secid, {})
            price = prices.get(secid)
            for raw in inv_list:
                try:
                    inv = InvalidationCondition.model_validate(raw)
                except Exception:
                    continue
                cond_type = inv.condition_type.upper()
                wc = _inv_to_wake_condition(inv, cond_type)
                hit, reason = evaluate_wake_condition(wc, price=price, features=feats)
                if hit:
                    self.tables.update_thesis_status(
                        row["thesis_id"], "invalidated", outcome="invalidated"
                    )
                    self.wake_bus.create_event(
                        "POSITION_RISK_TRIGGERED",
                        secid=secid,
                        priority="HIGH",
                        payload={"reason": reason or inv.description, "thesis_id": row["thesis_id"]},
                    )
                    wakes += 1
                    break

            conf_list = json.loads(row.get("confirmation_conditions_json") or "[]")
            boosted = False
            for raw in conf_list:
                try:
                    conf = ConfirmationCondition.model_validate(raw)
                except Exception:
                    continue
                wc = _inv_to_wake_condition(conf, conf.condition_type.upper())
                hit, _ = evaluate_wake_condition(wc, price=price, features=feats)
                if hit:
                    new_c = min(1.0, float(row["confidence_current"]) + 0.05)
                    self.tables.update_thesis_confidence(row["thesis_id"], new_c)
                    boosted = True
            if boosted:
                self.tables.update_thesis_status(row["thesis_id"], "active")
        return wakes


def _inv_to_wake_condition(inv: InvalidationCondition | ConfirmationCondition, ct: str):
    from agents.contracts import WakeCondition

    allowed = {
        "PRICE_BAND",
        "PRICE_BREAKOUT_ABOVE",
        "PRICE_BREAKDOWN_BELOW",
        "VOLUME_SPIKE",
        "VWAP_LOST",
        "VWAP_RECLAIMED",
        "FLOW_REVERSAL",
        "POSITION_PNL_ZONE",
        "TIME_RECHECK",
    }
    kind = ct if ct in allowed else "PRICE_BAND"
    return WakeCondition(
        condition_type=kind,  # type: ignore[arg-type]
        trigger_above=inv.threshold,
        trigger_below=inv.threshold,
        price_from=inv.threshold,
        price_to=inv.threshold,
        pnl_pct_below=inv.threshold,
        pnl_pct_above=inv.threshold,
    )
