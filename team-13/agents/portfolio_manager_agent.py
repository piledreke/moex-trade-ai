"""LLM portfolio manager — selects trades from ticker analyst opinions."""

from __future__ import annotations

import json
import uuid
from typing import Any

import config
from agents.prompts import portfolio_manager_system_prompt
from agents.schemas import MarketSessionDossier, PortfolioAgentDecision, TickerAgentDecision, TradeIntent
from portfolio_state import is_long_position, is_short_position
from agents.validators import (
    log_validation_error,
    parse_portfolio_decision,
    validate_portfolio_decision,
)
from clients.polza_client import PolzaClient
from logger_setup import log
from risk.llm_call_budget import LLMCallBudget
from prompt_framework.json_extract import extract_json_object

PROMPT_VERSION = "portfolio_manager_v2"


def build_portfolio_manager_payload(
    session: MarketSessionDossier,
    ticker_decisions: list[TickerAgentDecision],
) -> dict[str, Any]:
    """Slim payload for PM — no full ticker dossiers."""
    risk = session.risk_envelope
    return {
        "market_context": session.market_context,
        "market_overview": session.market_overview,
        "portfolio_state": session.portfolio_state,
        "open_positions": session.open_positions,
        "ticker_decisions": [d.model_dump(mode="json") for d in ticker_decisions],
        "risk_envelope": risk,
        "daily_trade_context": session.daily_trade_context,
        "constraints": {
            "MAX_TRADES_PER_CYCLE": config.MAX_TRADES_PER_CYCLE,
            "entry_window_ok": risk.get("entry_window_ok", True),
            "entry_window_reason": risk.get("entry_window_reason", ""),
        },
    }


class PortfolioManagerAgent:
    def __init__(self, polza: PolzaClient | None = None):
        self.polza = polza or PolzaClient()
        self.model = config.PORTFOLIO_MANAGER_MODEL
        self._enabled = config.ENABLE_LLM and config.AGENTIC_USE_PORTFOLIO_MANAGER
        self._budget = LLMCallBudget()

    def decide(
        self,
        session: MarketSessionDossier,
        ticker_decisions: list[TickerAgentDecision],
    ) -> tuple[PortfolioAgentDecision, str, str]:
        if not self._enabled or not config.POLZA_API_KEY:
            return self._deterministic_fallback(session, ticker_decisions), "", "fallback"

        ok, reason = self._budget.can_call("portfolio_manager", self.model)
        if not ok:
            fb = self._deterministic_fallback(session, ticker_decisions)
            fb.portfolio_comment = reason
            return fb, "", "fallback"

        from agents.prompt_messages import build_portfolio_manager_user_content

        payload = build_portfolio_manager_payload(session, ticker_decisions)
        messages = [
            {"role": "system", "content": portfolio_manager_system_prompt()},
            {
                "role": "user",
                "content": build_portfolio_manager_user_content(payload),
            },
        ]

        raw = self.polza.chat(
            messages,
            model=self.model,
            temperature=config.LLM_TEMPERATURE,
            max_tokens=config.LLM_MAX_TOKENS,
            timeout=config.POLZA_TIMEOUT_SEC,
        )
        self._budget.record_call("portfolio_manager", self.model)
        if not raw:
            if config.AGENTIC_FALLBACK_ON_LLM_ERROR:
                return self._deterministic_fallback(session, ticker_decisions), "", "fallback"
            raise RuntimeError("Portfolio LLM unavailable")

        try:
            data = extract_json_object(raw)
            decision = parse_portfolio_decision(data)
        except Exception as e:
            log_validation_error("PortfolioManagerAgent", str(e), raw)
            if config.AGENTIC_FALLBACK_ON_LLM_ERROR:
                return self._deterministic_fallback(session, ticker_decisions), raw, "fallback"
            raise

        universe = set(config.TICKERS)
        validated, status, _ = validate_portfolio_decision(
            decision,
            universe=universe,
            max_trades=config.MAX_TRADES_PER_CYCLE,
            risk_envelope=session.risk_envelope,
            positions=session.portfolio_state.get("positions", {}),
        )
        for intent in validated.decisions:
            if not intent.intent_id:
                intent.intent_id = uuid.uuid4().hex[:16]
        return validated, raw, status

    def _deterministic_fallback(
        self,
        session: MarketSessionDossier,
        ticker_decisions: list[TickerAgentDecision],
    ) -> PortfolioAgentDecision:
        """Conservative: only EXIT/TRIM with high urgency from ticker agents."""
        intents: list[TradeIntent] = []
        skipped: list[dict] = []
        positions = session.portfolio_state.get("positions", {})
        allow_buys = session.portfolio_state.get("_allow_buys", True)
        allow_shorts = session.portfolio_state.get("_allow_shorts", False)

        for td in ticker_decisions:
            pos = positions.get(td.secid, {})
            if td.action in ("WATCH", "HOLD"):
                skipped.append({"secid": td.secid, "reason": td.action})
                continue
            if td.action in ("TRIM", "EXIT") and is_long_position(pos):
                intents.append(
                    TradeIntent(
                        intent_id=uuid.uuid4().hex[:16],
                        secid=td.secid,
                        action=td.action,
                        quantity=td.desired_quantity or int(pos["quantity"]),
                        priority=td.urgency,
                        reasoning=td.thesis,
                        source_agent_thesis=td.thesis,
                    )
                )
            elif td.action in ("COVER", "TRIM_SHORT") and is_short_position(pos):
                intents.append(
                    TradeIntent(
                        intent_id=uuid.uuid4().hex[:16],
                        secid=td.secid,
                        action=td.action,
                        quantity=td.desired_quantity or int(pos["quantity"]),
                        priority=td.urgency,
                        reasoning=td.thesis,
                        source_agent_thesis=td.thesis,
                    )
                )
            elif td.action in ("BUY", "ADD") and not allow_buys:
                skipped.append({"secid": td.secid, "reason": "buys blocked outside entry window"})
            elif td.action in ("SHORT", "ADD_SHORT") and not allow_shorts:
                skipped.append({"secid": td.secid, "reason": "shorts blocked"})
            elif td.action in ("BUY", "ADD") and td.data_concerns:
                skipped.append({"secid": td.secid, "reason": "data concerns in fallback"})
            elif td.action in ("BUY", "ADD") and td.conviction == "HIGH" and td.desired_cash_rub:
                intents.append(
                    TradeIntent(
                        intent_id=uuid.uuid4().hex[:16],
                        secid=td.secid,
                        action=td.action,
                        cash_rub=td.desired_cash_rub,
                        priority=td.urgency,
                        reasoning=td.thesis,
                        source_agent_thesis=td.thesis,
                    )
                )
            elif (
                td.action in ("SHORT", "ADD_SHORT")
                and td.conviction == "HIGH"
                and td.desired_cash_rub
            ):
                intents.append(
                    TradeIntent(
                        intent_id=uuid.uuid4().hex[:16],
                        secid=td.secid,
                        action=td.action,
                        cash_rub=td.desired_cash_rub,
                        priority=td.urgency,
                        reasoning=td.thesis,
                        source_agent_thesis=td.thesis,
                    )
                )

        intents.sort(
            key=lambda x: (
                0 if x.action in ("EXIT", "TRIM", "COVER", "TRIM_SHORT") else 1,
                {"HIGH": 3, "MEDIUM": 2, "LOW": 1}.get(x.priority, 1),
            ),
        )
        intents = intents[: config.MAX_TRADES_PER_CYCLE]
        return PortfolioAgentDecision(
            decisions=intents,
            skipped_opportunities=skipped,
            portfolio_comment="Deterministic fallback — LLM unavailable or disabled",
        )
