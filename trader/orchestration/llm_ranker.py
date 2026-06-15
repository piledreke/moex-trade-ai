"""LLM ranks only pre-approved candidates — cannot add tickers or break rules."""

from __future__ import annotations

import json
import os
from typing import Optional

import config
from clients.polza_client import PolzaClient
from logger_setup import log
from orchestration.schemas import TradeCandidate, TradeDecision
from orchestration.signal_fusion import deterministic_priority
from orchestration.agent_trace import AgentTrace
from prompt_framework.llm_runner import ValidationStatus, run_prompt
from prompt_framework.logging import LLMCallRecord
from prompt_framework.registry import get_registry
from prompt_framework.schemas.trader import LLMRankOutput
from prompt_framework.validators import post_validate_ranker
from storage.ledger import Ledger

PROMPT_ID = "trader.rank"


class _PolzaRunnerAdapter:
    def __init__(self, polza: PolzaClient):
        self._polza = polza

    def chat(self, messages: list[dict[str, str]], **kwargs: object) -> str | None:
        return self._polza.chat(
            messages,
            temperature=kwargs.get("temperature"),  # type: ignore[arg-type]
            timeout=config.LLM_TIMEOUT_SECONDS if hasattr(config, "LLM_TIMEOUT_SECONDS") else None,
        )


class LLMRanker:
    def __init__(self, polza: PolzaClient | None = None, ledger: Ledger | None = None):
        self.polza = polza or PolzaClient()
        self.ledger = ledger or Ledger()
        self._registry = get_registry()
        self._enabled = getattr(config, "ENABLE_LLM", True)

    def rank(
        self,
        approved: list[TradeCandidate],
        portfolio_state: dict,
        max_trades: int,
        trace: AgentTrace | None = None,
    ) -> list[TradeDecision]:
        if not approved:
            return []

        if not self._enabled or not config.POLZA_API_KEY:
            log.info("LLM disabled (ENABLE_LLM or API key) — deterministic ranking")
            return self._deterministic_rank(approved, max_trades)

        if self._skip_llm_obvious(approved):
            log.info("Single obvious candidate — skipping LLM rank")
            return self._deterministic_rank(approved, max_trades)

        allowed_map = {c.decision_id: c for c in approved}
        payload = self._build_payload(approved, portfolio_state, max_trades)
        prompt_text = json.dumps(payload, ensure_ascii=False, indent=2)

        def _log_call(rec: LLMCallRecord) -> None:
            if getattr(config, "LLM_LOG_CALLS", True):
                self.ledger.save_llm_call(rec)

        result = run_prompt(
            self._registry,
            PROMPT_ID,
            {"payload_json": prompt_text},
            _PolzaRunnerAdapter(self.polza),
            component="trader.main_agent",
            model=config.TRADING_MODEL,
            enabled=True,
            on_call=_log_call,
        )

        if trace:
            trace.llm_exchange(
                prompt_text,
                result.raw_text,
                prompt_id=PROMPT_ID,
                prompt_version=self._registry.get(PROMPT_ID).version,
                validation_status=result.validation_status.value,
            )

        if result.ok and isinstance(result.parsed, LLMRankOutput):
            validated = post_validate_ranker(
                result.parsed,
                allowed_map,
                max_trades,
                portfolio_cash=portfolio_state.get("cash_rub"),
            )
            decisions = self._decisions_from_llm(validated, allowed_map)
            if decisions:
                return decisions

        log.info(
            "LLM unavailable or invalid (%s) — deterministic ranking",
            result.validation_status.value,
        )
        return self._deterministic_rank(approved, max_trades)

    def _skip_llm_obvious(self, approved: list[TradeCandidate]) -> bool:
        if os.environ.get("LLM_USE_FOR_BORDERLINE_ONLY", "").strip().lower() not in (
            "1",
            "true",
            "yes",
            "on",
        ):
            return False
        actionable = [c for c in approved if c.action != "HOLD"]
        if len(actionable) != 1:
            return False
        c = actionable[0]
        return (c.priority_score or 0) >= 0.85 and c.confidence >= 0.8

    def _build_payload(
        self,
        candidates: list[TradeCandidate],
        portfolio_state: dict,
        max_trades: int,
    ) -> dict:
        items = []
        for c in candidates:
            items.append(
                {
                    "decision_id": c.decision_id,
                    "action": c.action,
                    "ticker": c.ticker,
                    "max_quantity": c.quantity,
                    "max_cash_rub": c.cash_rub,
                    "confidence": c.confidence,
                    "priority_score": c.priority_score,
                    "news_signal": c.news_payload.get("signal"),
                    "tech_action": c.tech_payload.get("recommended_action"),
                    "reasoning_hint": c.reasoning[:120],
                }
            )
        return {
            "allowed_candidates": items,
            "max_trades": max_trades,
            "cash_rub": portfolio_state.get("cash_rub"),
            "positions": {
                k: v.get("quantity")
                for k, v in portfolio_state.get("positions", {}).items()
            },
        }

    def _parse_and_validate(
        self,
        content: str,
        allowed_map: dict[str, TradeCandidate],
        max_trades: int,
        portfolio_cash: float | None = None,
    ) -> list[TradeDecision]:
        """Backward-compatible parse path used by tests."""
        from prompt_framework.json_extract import extract_json_object

        try:
            data = extract_json_object(content)
            parsed = LLMRankOutput.model_validate(data)
        except Exception:
            return []
        validated = post_validate_ranker(
            parsed, allowed_map, max_trades, portfolio_cash=portfolio_cash
        )
        return self._decisions_from_llm(validated, allowed_map)

    def _decisions_from_llm(
        self,
        validated: list,
        allowed_map: dict[str, TradeCandidate],
    ) -> list[TradeDecision]:
        out: list[TradeDecision] = []
        for d in validated:
            base = allowed_map.get(d.decision_id)
            if not base:
                continue
            out.append(
                TradeDecision(
                    decision_id=base.decision_id,
                    action=base.action,
                    ticker=base.ticker,
                    quantity=d.quantity,
                    cash_rub=d.cash_rub,
                    confidence=float(d.confidence or base.confidence),
                    reasoning=base.reasoning,
                    news_payload=base.news_payload,
                    tech_payload=base.tech_payload,
                    risk_payload=base.risk_payload,
                    llm_reasoning=d.reasoning or "",
                    final_reason=base.final_reason,
                    status="approved",
                )
            )
        return out

    def _deterministic_rank(
        self, approved: list[TradeCandidate], max_trades: int
    ) -> list[TradeDecision]:
        sorted_c = sorted(
            approved,
            key=lambda c: (
                c.priority_score
                or deterministic_priority(c.news_payload, c.tech_payload)
            ),
            reverse=True,
        )
        out: list[TradeDecision] = []
        for c in sorted_c[:max_trades]:
            if c.action == "HOLD":
                continue
            out.append(
                TradeDecision(
                    decision_id=c.decision_id,
                    action=c.action,
                    ticker=c.ticker,
                    quantity=c.quantity,
                    cash_rub=c.cash_rub,
                    confidence=c.confidence,
                    reasoning=c.reasoning,
                    news_payload=c.news_payload,
                    tech_payload=c.tech_payload,
                    risk_payload=c.risk_payload,
                    final_reason=c.final_reason,
                    status="approved",
                )
            )
        return out
