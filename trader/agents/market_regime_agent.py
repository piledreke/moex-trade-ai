"""LLM market regime assessment."""

from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from typing import Any

import config
from agents.contracts import MarketRegime, NextWakePolicy, RegimeImplications
from clients.polza_client import PolzaClient
from clients.tech_advisor_client import TechAdvisorClient
from clients.telegram_news_client import TelegramNewsClient
from logger_setup import log
from prompt_framework.json_extract import extract_json_object
from storage.agent_tables import AgentTables

MSK = timezone(timedelta(hours=3))

PROMPT_VERSION = "market_regime_v1"

_REGIME_ALIASES: dict[str, str] = {
    "BULLISH": "BULL",
    "BEARISH": "BEAR",
    "RISK_ON": "BULL",
    "RISK_OFF_VOL": "RISK_OFF",
}


def _normalize_regime_label(raw: Any) -> Any:
    if isinstance(raw, str):
        key = raw.strip().upper().replace(" ", "_")
        return _REGIME_ALIASES.get(key, key)
    return raw


class MarketRegimeAgent:
    def __init__(
        self,
        polza: PolzaClient | None = None,
        tech: TechAdvisorClient | None = None,
        news: TelegramNewsClient | None = None,
        tables: AgentTables | None = None,
    ):
        self.polza = polza or PolzaClient()
        self.tech = tech or TechAdvisorClient(config.TECH_ADVISOR_BASE_URL)
        self.news = news or TelegramNewsClient(config.TELEGRAM_NEWS_BASE_URL)
        self.tables = tables or AgentTables()
        self.model = config.PORTFOLIO_MANAGER_MODEL

    def build_input_payload(self, market_context: dict | None = None) -> dict[str, Any]:
        mctx = market_context or self.tech.get_market_context()
        tech_recs = self.tech.get_recommendations()
        scores = [
            float(v.get("technical_score", 0) or 0) for v in tech_recs.values()
        ]
        up = sum(1 for s in scores if s >= 55)
        down = sum(1 for s in scores if s <= 45)
        prev = self.tables.get_latest_regime()
        return {
            "market_context": mctx,
            "breadth": {"tickers_up": up, "tickers_down": down, "avg_score": sum(scores) / len(scores) if scores else 50},
            "previous_regime": prev,
            "universe_size": len(config.TICKERS),
        }

    def assess(self, market_context: dict | None = None) -> MarketRegime:
        if not config.ENABLE_MARKET_REGIME_AGENT or not config.POLZA_API_KEY:
            return self._heuristic_regime(market_context)

        payload = self.build_input_payload(market_context)
        from agents.prompts import TRADING_ECONOMICS_FOOTER

        system = (
            "You are a market regime analyst for MOEX equities. "
            "Return JSON matching MarketRegime schema: regime, confidence, narrative, "
            "implications (favor_longs, favor_shorts, size_multiplier 0-1, avoid_* flags), "
            "valid_until_minutes, optional next_wake_policy."
            f"\n{TRADING_ECONOMICS_FOOTER}"
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)},
        ]
        raw = self.polza.chat(
            messages,
            model=self.model,
            temperature=0.2,
            max_tokens=1500,
            timeout=config.POLZA_TIMEOUT_SEC,
        )
        if not raw:
            return self._heuristic_regime(market_context)
        try:
            data = extract_json_object(raw)
            if isinstance(data, dict) and "regime" in data:
                data = {**data, "regime": _normalize_regime_label(data["regime"])}
            regime = MarketRegime.model_validate(data)
        except Exception as e:
            log.warning(f"MarketRegimeAgent parse failed: {e}")
            return self._heuristic_regime(market_context)
        regime.valid_until_minutes = min(
            config.THESIS_MAX_VALID_MINUTES,
            max(15, regime.valid_until_minutes),
        )
        self.tables.save_market_regime(regime)
        return regime

    def _heuristic_regime(self, market_context: dict | None = None) -> MarketRegime:
        tech_recs = self.tech.get_recommendations()
        scores = [float(v.get("technical_score", 0) or 0) for v in tech_recs.values()]
        avg = sum(scores) / len(scores) if scores else 50.0
        label = "NEUTRAL"
        if avg >= 58:
            label = "BULL"
        elif avg <= 42:
            label = "BEAR"
        regime = MarketRegime(
            regime=label,  # type: ignore[arg-type]
            confidence=0.55,
            narrative=f"Heuristic avg technical score {avg:.1f}",
            implications=RegimeImplications(
                favor_longs=avg >= 50,
                favor_shorts=config.ENABLE_SHORT_TRADING and avg < 48,
                size_multiplier=0.8 if avg < 45 else 1.0,
            ),
            valid_until_minutes=config.REGIME_REVIEW_INTERVAL_MINUTES,
            next_wake_policy=NextWakePolicy(
                min_sleep_minutes=config.REGIME_REVIEW_INTERVAL_MINUTES,
                max_sleep_minutes=config.REGIME_REVIEW_INTERVAL_MINUTES + 15,
            ),
        )
        if config.ENABLE_MARKET_REGIME_AGENT:
            self.tables.save_market_regime(regime)
        return regime

    def regime_review_due(self, last_ts: datetime | None) -> bool:
        if last_ts is None:
            return True
        elapsed = (datetime.now(MSK) - last_ts.astimezone(MSK)).total_seconds()
        return elapsed >= config.REGIME_REVIEW_INTERVAL_MINUTES * 60
