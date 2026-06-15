"""LLM alert planner for per-ticker wake conditions."""

from __future__ import annotations

import json

import config
from alerting.prompts import alert_planner_system_prompt
from alerting.schemas import AlertPlan
from agents.schemas import TickerDossier
from clients.polza_client import PolzaClient
from logger_setup import log
from prompt_framework.json_extract import extract_json_object


class AlertPlannerAgent:
    def __init__(self, polza: PolzaClient | None = None):
        self.polza = polza or PolzaClient()
        self.model = config.ALERT_PLANNER_MODEL or config.TRADING_MODEL

    async def plan_alerts_for_ticker_async(
        self,
        dossier: TickerDossier,
        portfolio_state: dict,
        risk_envelope: dict,
        *,
        prior_sticky_thesis: dict | None = None,
    ) -> AlertPlan:
        if not config.ENABLE_LLM or not config.POLZA_API_KEY:
            return AlertPlan(
                secid=dossier.secid,
                current_action="WATCH",
                current_reason="LLM disabled",
            )
        payload = {
            "dossier": dossier.model_dump(mode="json"),
            "portfolio_state": portfolio_state,
            "risk_envelope": risk_envelope,
            "prior_sticky_thesis": prior_sticky_thesis,
        }
        messages = [
            {"role": "system", "content": alert_planner_system_prompt()},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)},
        ]
        raw = self.polza.chat(messages, model=self.model, timeout=config.POLZA_TIMEOUT_SEC)
        if not raw:
            return AlertPlan(
                secid=dossier.secid,
                current_action="HOLD",
                current_reason="LLM unavailable",
            )
        try:
            data = extract_json_object(raw)
            return AlertPlan.model_validate(data)
        except Exception as exc:
            log.warning(f"AlertPlannerAgent parse failed for {dossier.secid}: {exc}")
            return AlertPlan(
                secid=dossier.secid,
                current_action="WATCH",
                current_reason=str(exc),
            )
