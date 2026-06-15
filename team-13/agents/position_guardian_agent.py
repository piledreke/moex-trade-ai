"""Per-position guardian plans (long and short)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import config
from agents.contracts import NextWakePolicy, PositionGuardianPlan, PositionSide, TrailingProtection, WakeCondition
from risk.position_exit_rules import evaluate_position_exit
from agents.ticker_analyst_agent import TickerAnalystAgent
from agents.schemas import TickerDossier
from agents.ticker_dossier import TickerDossierBuilder
from portfolio_state import is_short_position
from storage.agent_tables import AgentTables

MSK = timezone(timedelta(hours=3))


class PositionGuardianAgent:
    def __init__(
        self,
        dossier_builder: TickerDossierBuilder | None = None,
        ticker_agent: TickerAnalystAgent | None = None,
        tables: AgentTables | None = None,
    ):
        self.dossier_builder = dossier_builder or TickerDossierBuilder()
        self.ticker_agent = ticker_agent or TickerAnalystAgent()
        self.tables = tables or AgentTables()

    def position_id(self, secid: str, pos: dict) -> str:
        direction = pos.get("direction", "B")
        qty = int(pos.get("quantity", 0) or 0)
        return f"{secid.upper()}:{direction}:{qty}"

    def build_plan_from_position(
        self,
        secid: str,
        pos: dict,
        *,
        dossier: TickerDossier | None = None,
        risk_envelope: dict | None = None,
    ) -> PositionGuardianPlan:
        side: PositionSide = "SHORT" if is_short_position(pos) else "LONG"
        price = float(dossier.current_price if dossier else pos.get("avg_price", 0) or 0)
        det = evaluate_position_exit(
            pos,
            secid=secid,
            price=price,
            microstructure_weak=False,
            flow_reversing=False,
        )
        if det and det.suggested_action != "HOLD":
            plan = PositionGuardianPlan(
                secid=secid.upper(),
                side=side,
                keep_position=det.suggested_action in ("HOLD", "ADD", "ADD_SHORT"),
                suggested_action=det.suggested_action,  # type: ignore[arg-type]
                wake_conditions=_default_wake_conditions(side),
                trailing_protection=TrailingProtection(),
                next_review_in_minutes=config.TIME_STOP_MINUTES_DEFAULT,
                narrative=det.reason,
            )
            return plan
        if config.ENABLE_POSITION_GUARDIAN and dossier and config.POLZA_API_KEY:
            decision, _, _ = self.ticker_agent.analyze(
                dossier, risk_envelope or {}, market_context_summary={}
            )
            action = decision.action
            if side == "SHORT" and action in ("COVER", "TRIM_SHORT"):
                suggested = action  # type: ignore[assignment]
            elif side == "LONG" and action in ("TRIM", "EXIT", "ADD"):
                suggested = action  # type: ignore[assignment]
            else:
                suggested = "HOLD"
            plan = PositionGuardianPlan(
                secid=secid.upper(),
                side=side,
                keep_position=suggested in ("HOLD", "ADD", "ADD_SHORT"),
                suggested_action=suggested,  # type: ignore[arg-type]
                wake_conditions=_default_wake_conditions(side),
                next_review_in_minutes=decision.time_horizon_minutes,
                narrative=decision.thesis,
            )
            if decision.next_wake_policy:
                plan.next_review_in_minutes = min(
                    plan.next_review_in_minutes,
                    decision.next_wake_policy.max_sleep_minutes,
                )
        else:
            plan = PositionGuardianPlan(
                secid=secid.upper(),
                side=side,
                keep_position=True,
                suggested_action="HOLD",
                wake_conditions=_default_wake_conditions(side),
                trailing_protection=TrailingProtection(),
                next_review_in_minutes=30,
            )
        return plan

    def sync_guardians(
        self,
        positions: dict[str, dict],
        *,
        portfolio_state: dict,
        algopack: dict,
        news: dict,
        marketdata: dict,
        risk_envelope: dict,
        recent_bot_trades: list[dict] | None = None,
    ) -> int:
        if not config.ENABLE_POSITION_GUARDIAN:
            return 0
        count = 0
        for secid, pos in positions.items():
            qty = int(pos.get("quantity", 0) or 0)
            if qty <= 0:
                continue
            secid = secid.upper()
            news_signal = news.get(secid)
            recent_news = (
                (news_signal or {}).get("recent_news", []) if news_signal else []
            )
            dossier = self.dossier_builder.build_dossier(
                secid=secid,
                portfolio_state=portfolio_state,
                algopack_data=algopack.get(secid, {}),
                tech_features=algopack.get(secid, {}),
                news_signal=news_signal,
                recent_news=recent_news,
                marketdata=marketdata.get(secid, {}),
                recent_bot_trades=recent_bot_trades or [],
            )
            plan = self.build_plan_from_position(
                secid, pos, dossier=dossier, risk_envelope=risk_envelope
            )
            pid = self.position_id(secid, pos)
            next_review = (
                datetime.now(MSK) + timedelta(minutes=max(5, plan.next_review_in_minutes))
            ).isoformat()
            self.tables.upsert_guardian(
                position_id=pid,
                secid=secid,
                side=plan.side,
                plan=plan,
                next_review_at=next_review,
            )
            count += 1
        return count


def _default_wake_conditions(side: PositionSide) -> list[WakeCondition]:
    if side == "SHORT":
        return [
            WakeCondition(condition_type="VWAP_RECLAIMED"),
            WakeCondition(condition_type="POSITION_PNL_ZONE", pnl_pct_below=-0.02),
        ]
    return [
        WakeCondition(condition_type="VWAP_LOST"),
        WakeCondition(condition_type="POSITION_PNL_ZONE", pnl_pct_below=-0.02),
    ]
