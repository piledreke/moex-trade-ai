"""Per-ticker phase checkpoint for Hydrate-Reason-Mutate."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import config
from agents.schemas import TickerAgentDecision, ValidatedTradeDecision
from storage.ledger import Ledger

_PHASES = frozenset(
    {"FLAT", "ACCUMULATION", "DISTRIBUTION", "TREND_LONG", "TREND_SHORT"}
)


def _thesis_hash(decision: TickerAgentDecision | None, sticky: dict | None) -> str | None:
    payload = ""
    if decision and decision.thesis:
        payload = decision.thesis[:200]
    elif sticky:
        payload = json.dumps(sticky, sort_keys=True, default=str)[:200]
    if not payload:
        return None
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def phase_from_action(action: str, *, traded: bool) -> str:
    if traded and action in ("BUY", "ADD"):
        return "TREND_LONG"
    if traded and action in ("SHORT", "ADD_SHORT"):
        return "TREND_SHORT"
    if action in ("TRIM", "EXIT", "COVER", "TRIM_SHORT"):
        return "DISTRIBUTION"
    if action in ("BUY", "ADD"):
        return "ACCUMULATION"
    if action in ("SHORT", "ADD_SHORT"):
        return "TREND_SHORT"
    return "FLAT"


class AgentCheckpoint:
    def __init__(self, ledger: Ledger | None = None):
        self.ledger = ledger or Ledger(config.LEDGER_DB_PATH)

    def get(self, secid: str) -> dict[str, Any] | None:
        if not config.ENABLE_AGENT_STATE_CHECKPOINT:
            return None
        return self.ledger.get_agent_state_checkpoint(secid)

    def upsert_from_decision(
        self,
        decision: TickerAgentDecision,
        *,
        traded: bool = False,
        sticky: dict | None = None,
        bracket_geometry: dict | None = None,
    ) -> None:
        if not config.ENABLE_AGENT_STATE_CHECKPOINT:
            return
        phase = phase_from_action(decision.action, traded=traded)
        self.ledger.upsert_agent_state_checkpoint(
            decision.secid,
            current_phase=phase,
            active_thesis_hash=_thesis_hash(decision, sticky),
            bracket_geometry_json=json.dumps(bracket_geometry or {}, ensure_ascii=False)
            if bracket_geometry
            else None,
        )

    def record_fill(
        self,
        validated: ValidatedTradeDecision,
        *,
        pnl_pct: float | None = None,
    ) -> None:
        if not config.ENABLE_AGENT_STATE_CHECKPOINT:
            return
        secid = validated.secid.upper()
        action = validated.intent_action or validated.action
        phase = phase_from_action(str(action), traded=True)
        row = self.ledger.get_agent_state_checkpoint(secid) or {}
        wins = int(row.get("consecutive_wins") or 0)
        losses = int(row.get("consecutive_losses") or 0)
        if pnl_pct is not None:
            if pnl_pct > 0:
                wins += 1
                losses = 0
            elif pnl_pct < 0:
                losses += 1
                wins = 0
        budget = float(row.get("daily_allocated_budget") or 0)
        if validated.cash_rub:
            budget += float(validated.cash_rub)
        bracket = {
            "stop_loss_pct": None,
            "intent_action": action,
        }
        self.ledger.upsert_agent_state_checkpoint(
            secid,
            current_phase=phase,
            consecutive_wins=wins,
            consecutive_losses=losses,
            daily_allocated_budget=budget,
            bracket_geometry_json=json.dumps(bracket, ensure_ascii=False),
        )

    def bump_outcome(self, secid: str, pnl_pct: float) -> None:
        if not config.ENABLE_AGENT_STATE_CHECKPOINT:
            return
        row = self.ledger.get_agent_state_checkpoint(secid) or {}
        wins = int(row.get("consecutive_wins") or 0)
        losses = int(row.get("consecutive_losses") or 0)
        if pnl_pct > 0:
            wins += 1
            losses = 0
        elif pnl_pct < 0:
            losses += 1
            wins = 0
        phase = row.get("current_phase") or "FLAT"
        if phase == "DISTRIBUTION":
            phase = "FLAT"
        self.ledger.upsert_agent_state_checkpoint(
            secid,
            current_phase=str(phase),
            consecutive_wins=wins,
            consecutive_losses=losses,
        )
