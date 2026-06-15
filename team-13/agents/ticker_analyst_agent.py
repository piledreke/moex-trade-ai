"""LLM agent that analyzes a single ticker dossier."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import config
from agents.prompts import ticker_analyst_system_prompt
from agents.schemas import TickerAgentDecision, TickerDossier
from agents.ticker_dossier import should_run_ticker_agent
from agents.validators import (
    fallback_ticker_decision,
    log_validation_error,
    parse_ticker_decision,
    validate_ticker_decision,
)
from clients.polza_client import PolzaClient
from logger_setup import log
from risk.llm_call_budget import LLMCallBudget
from prompt_framework.json_extract import extract_json_object

PROMPT_VERSION = "ticker_analyst_v2"


class TickerAnalystAgent:
    def __init__(self, polza: PolzaClient | None = None):
        self.polza = polza or PolzaClient()
        self.model = config.TICKER_ANALYST_MODEL
        self._enabled = config.ENABLE_LLM and config.AGENTIC_USE_TICKER_AGENTS
        self._budget = LLMCallBudget()

    def analyze(
        self,
        dossier: TickerDossier,
        risk_envelope: dict[str, Any],
        market_context_summary: dict[str, Any] | None = None,
    ) -> tuple[TickerAgentDecision, str, str]:
        """Returns (decision, raw_llm_output, validation_status)."""
        secid = dossier.secid.upper()
        position_qty = int(dossier.current_position.get("quantity", 0) or 0)
        has_position = position_qty > 0
        has_long = dossier.current_position.get("side") == "long" or (
            has_position and dossier.current_position.get("direction", "B") != "S"
        )
        has_short = dossier.current_position.get("side") == "short" or (
            has_position and dossier.current_position.get("direction") == "S"
        )

        has_wake = bool(dossier.wake_trigger_context)
        if not should_run_ticker_agent(dossier, has_wake=has_wake):
            d = fallback_ticker_decision(secid, "WATCH", "Prefilter skip — low activity")
            return d, "", "fallback"

        if not self._enabled or not config.POLZA_API_KEY:
            d = fallback_ticker_decision(secid, "WATCH", "LLM disabled")
            return d, "", "fallback"

        ok, reason = self._budget.can_call("ticker_analyst", self.model)
        if not ok:
            d = fallback_ticker_decision(secid, "WATCH", reason)
            return d, "", "fallback"

        from agents.prompt_messages import build_ticker_analyst_user_content

        messages = [
            {"role": "system", "content": ticker_analyst_system_prompt()},
            {
                "role": "user",
                "content": build_ticker_analyst_user_content(
                    dossier, risk_envelope, market_context_summary
                ),
            },
        ]

        raw = self.polza.chat(
            messages,
            model=self.model,
            temperature=config.LLM_TEMPERATURE,
            max_tokens=config.LLM_MAX_TOKENS,
            timeout=config.POLZA_TIMEOUT_SEC,
        )
        self._budget.record_call("ticker_analyst", self.model)
        if not raw:
            if config.AGENTIC_FALLBACK_ON_LLM_ERROR:
                return fallback_ticker_decision(secid, "WATCH", "LLM unavailable"), "", "fallback"
            raise RuntimeError("LLM unavailable")

        try:
            data = extract_json_object(raw)
            decision = parse_ticker_decision(data, secid)
        except Exception as e:
            log_validation_error("TickerAnalystAgent", str(e), raw)
            if config.AGENTIC_FALLBACK_ON_LLM_ERROR:
                return fallback_ticker_decision(secid, "WATCH", str(e)), raw, "fallback"
            raise

        validated, status, _ = validate_ticker_decision(
            decision,
            has_position=has_position,
            position_qty=position_qty,
            has_long=has_long,
            has_short=has_short,
            data_quality_ok=dossier.data_quality.overall_ok,
            max_single_order_cash=float(risk_envelope.get("max_single_order_cash_rub", config.MAX_SINGLE_ORDER_CASH_RUB)),
            max_additional_position_cash=float(risk_envelope.get("max_additional_position_cash_rub", config.INITIAL_CAPITAL)),
            allow_shorts=bool(risk_envelope.get("allow_shorts", False)),
            regime_label=str(
                (market_context_summary or {}).get("regime_label", "")
            ),
        )
        return validated, raw, status

    async def analyze_async(
        self,
        dossier: TickerDossier,
        risk_envelope: dict[str, Any],
        market_context_summary: dict[str, Any] | None = None,
    ) -> tuple[TickerAgentDecision, str, str]:
        return await asyncio.to_thread(
            self.analyze, dossier, risk_envelope, market_context_summary
        )

    async def analyze_batch(
        self,
        dossiers: list[TickerDossier],
        risk_envelope: dict[str, Any],
        market_context_summary: dict[str, Any] | None = None,
    ) -> list[tuple[TickerAgentDecision, str, str]]:
        sem = asyncio.Semaphore(config.AGENTIC_TICKER_CONCURRENCY)

        async def _one(d: TickerDossier):
            async with sem:
                return await self.analyze_async(d, risk_envelope, market_context_summary)

        return list(await asyncio.gather(*[_one(d) for d in dossiers]))
