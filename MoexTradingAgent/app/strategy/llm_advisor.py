"""Optional LLM advisory layer (Polza AI) via shared prompt_framework."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional

from pydantic import ValidationError

from app.clients.polza_client import PolzaClient
from app.config import Settings, get_settings
from app.features.feature_builder import FeatureBundle
from app.logging_config import get_logger
from app.storage.repository import Repository
from app.strategy.scoring import ScoreBreakdown
from prompt_framework.llm_runner import run_prompt
from prompt_framework.logging import LLMCallRecord
from prompt_framework.registry import get_registry
from prompt_framework.schemas.tech import LLMAdvisorAdjustment
from prompt_framework.validators import post_validate_advisor

_LOG = get_logger(__name__)

PROMPT_ID = "tech.advisor"

_SCHEMA_TEXT = (
    "{\n"
    '  "score_adjustment": integer between -10 and 10,\n'
    '  "confidence_adjustment": number between -0.15 and 0.15,\n'
    '  "final_comment": string,\n'
    '  "risks": [string],\n'
    '  "supporting_reasons": [string],\n'
    '  "should_keep_hard_veto": boolean,\n'
    '  "disagreement": boolean\n'
    "}"
)


class _MoexPolzaAdapter:
    def __init__(self, client: PolzaClient):
        self._client = client

    def chat(self, messages: list[dict[str, str]], **kwargs: Any) -> str | None:
        system = messages[0]["content"] if messages else ""
        user = messages[1]["content"] if len(messages) > 1 else ""
        resp = self._client.chat_json(
            system_prompt=system,
            user_prompt=user,
            temperature=float(kwargs.get("temperature", 0.1)),
            max_tokens=2000,
            request_json=True,
        )
        text = (resp.get("text") or "").strip()
        reasoning = (resp.get("reasoning") or "").strip()
        return text or reasoning or None


# Backward-compatible alias for tests / imports
LLMResponse = LLMAdvisorAdjustment


class LLMAdvisor:
    """Computes the LLM-side adjustment to ``technical_score`` / ``confidence``."""

    def __init__(
        self,
        repo: Repository,
        client: Optional[PolzaClient] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repo = repo
        self.client = client or PolzaClient(self.settings)
        self._registry = get_registry()

    @property
    def enabled(self) -> bool:
        return self.client.enabled and self.settings.enable_llm

    def evaluate(
        self,
        bundle: FeatureBundle,
        breakdown: ScoreBreakdown,
        deterministic_decision: Dict[str, Any],
        intent: str,
    ) -> Dict[str, Any]:
        if not self.enabled:
            return {"used": False, "response": None, "comment": None}

        hard_veto = bool(deterministic_decision.get("hard_veto"))
        feature_pack = self._compact_feature_pack(
            bundle, breakdown, deterministic_decision, intent
        )
        feature_hash = self._hash(feature_pack)
        tpl = self._registry.get(PROMPT_ID)
        cache_key = f"{tpl.version}:{feature_hash}"
        cached = self.repo.get_llm_cache(cache_key)
        if cached is not None:
            try:
                parsed = LLMAdvisorAdjustment.model_validate(cached)
                parsed = post_validate_advisor(parsed, hard_veto=hard_veto)
                return {
                    "used": True,
                    "response": parsed,
                    "comment": parsed.final_comment,
                    "cached": True,
                }
            except ValidationError:
                pass

        user_vars = {
            "secid": bundle.secid,
            "intent": intent,
            "deterministic_block": json.dumps(
                deterministic_decision, ensure_ascii=False, indent=2
            ),
            "features_block": json.dumps(
                feature_pack["features"], ensure_ascii=False, indent=2
            ),
            "schema_block": _SCHEMA_TEXT,
        }

        def _on_call(rec: LLMCallRecord) -> None:
            self.repo.log_llm_call(
                secid=bundle.secid,
                prompt_version=rec.prompt_version,
                model=rec.model or self.client.model,
                feature_hash=feature_hash,
                prompt=rec.request_json,
                response=rec.response_text,
                usage=None,
                success=rec.validation_status == "ok",
                error=rec.validation_error or None,
            )

        try:
            result = run_prompt(
                self._registry,
                PROMPT_ID,
                user_vars,
                _MoexPolzaAdapter(self.client),
                component="moex.tech_advisor",
                model=self.client.model,
                enabled=True,
                on_call=_on_call,
            )
        except Exception as exc:
            _LOG.warning("llm_call_failed", extra={"secid": bundle.secid, "error": str(exc)})
            return {"used": False, "response": None, "comment": None}

        if not result.ok or result.parsed is None:
            return {"used": False, "response": None, "comment": None}

        parsed = post_validate_advisor(
            result.parsed,  # type: ignore[arg-type]
            hard_veto=hard_veto,
        )
        self.repo.put_llm_cache(cache_key, parsed.model_dump())
        return {
            "used": True,
            "response": parsed,
            "comment": parsed.final_comment,
            "cached": False,
        }

    def _compact_feature_pack(
        self,
        bundle: FeatureBundle,
        breakdown: ScoreBreakdown,
        deterministic_decision: Dict[str, Any],
        intent: str,
    ) -> Dict[str, Any]:
        keep_feature_keys = (
            "return_1_bar",
            "return_3_bar",
            "return_6_bar",
            "return_12_bar",
            "intraday_return_from_open",
            "ema_9_above_21",
            "close_above_ema21",
            "distance_to_vwap_pct",
            "rsi14",
            "bollinger_z",
            "realized_vol",
            "atr_5m",
            "volume_zscore",
            "value_zscore",
            "buy_volume_ratio",
            "sell_volume_ratio",
            "disb_now",
            "aggressive_buy_pressure",
            "put_cancel_ratio_b",
            "put_cancel_ratio_s",
            "net_cancel_pressure",
            "spread_bbo",
            "spread_1mio",
            "imbalance_bbo",
            "imbalance_vol",
            "liquidity_score",
            "slippage_1mio_bps",
            "alerts_positive_count",
            "alerts_negative_count",
            "alerts_reference_summary",
            "hi2_volume",
            "hi2_aggressive_buy",
            "hi2_aggressive_sell",
            "hi2_netflow_sell",
            "hi2_risk_level",
            "last_price",
        )
        features: Dict[str, Any] = {}
        for k in keep_feature_keys:
            features[k] = bundle.features.get(k)
        breakdown_block = {
            "trend_score": round(breakdown.trend_score, 2),
            "momentum_score": round(breakdown.momentum_score, 2),
            "volume_flow_score": round(breakdown.volume_flow_score, 2),
            "orderbook_liquidity_score": round(breakdown.orderbook_liquidity_score, 2),
            "alerts_score": round(breakdown.alerts_score, 2),
            "hi2_risk_adjustment": round(breakdown.hi2_risk_adjustment, 2),
            "risk_penalty": round(breakdown.risk_penalty, 2),
            "technical_score": round(breakdown.technical_score, 2),
            "confidence": round(breakdown.confidence, 3),
        }
        tpl = self._registry.get(PROMPT_ID)
        return {
            "secid": bundle.secid,
            "intent": intent,
            "strategy_version": self.settings.strategy_version,
            "prompt_version": tpl.version,
            "deterministic_decision": deterministic_decision,
            "breakdown": breakdown_block,
            "data_quality": bundle.data_quality,
            "features": features,
        }

    @staticmethod
    def _hash(payload: Dict[str, Any]) -> str:
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


def borderline_llm_needed(
    breakdown: ScoreBreakdown,
    *,
    hard_veto: bool,
    buy_threshold: float,
    hold_threshold: float,
) -> bool:
    """True when score is in the gray zone or risk flags conflict."""
    if hard_veto:
        return True
    score = breakdown.technical_score
    if hold_threshold <= score < buy_threshold:
        return True
    if breakdown.risk_penalty > 5 and score >= hold_threshold:
        return True
    return False
