"""HTTP client for ALGOPACK Technical Advisor (MoexTradingAgent)."""

from __future__ import annotations

from typing import Any

import requests

import config
from logger_setup import log


BUY_DENIED = {
    "recommended_action": "DO_NOT_BUY",
    "allow_action": False,
    "allow_buy": False,
    "confidence": 0.0,
    "technical_score": 0.0,
    "recommended_cash_rub": 0.0,
    "recommended_quantity": 0,
    "risk_flags": ["advisor_unavailable"],
    "reasons": ["Tech advisor unavailable — blocking new buys"],
    "source": "fallback",
}

EXIT_HOLD = {
    "recommended_action": "HOLD_POSITION",
    "allow_action": False,
    "recommended_sell_quantity": 0,
    "exit_urgency": "NONE",
    "confidence": 0.0,
    "technical_score": 0.0,
    "risk_flags": ["advisor_unavailable"],
    "reasons": ["Tech advisor unavailable — use risk fallback for exits"],
    "source": "fallback",
}


class TechAdvisorClient:
    def __init__(self, base_url: str, timeout: float | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout if timeout is not None else config.TECH_ADVISOR_TIMEOUT

    def health(self, timeout: float | None = None) -> dict:
        req_timeout = timeout if timeout is not None else self.timeout
        try:
            resp = requests.get(f"{self.base_url}/health", timeout=req_timeout)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            log.warning(f"Tech advisor health check failed: {e}")
            return {"status": "error", "error": str(e)}

    def _post_advice(self, payload: dict) -> dict:
        resp = requests.post(
            f"{self.base_url}/advice",
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def buy_check(
        self,
        secid: str,
        portfolio: str,
        news_score: float,
        news_confidence: float,
        news_reason: str,
        intended_cash_rub: float,
        portfolio_state: dict | None = None,
        current_position: dict | None = None,
    ) -> dict:
        payload: dict[str, Any] = {
            "secid": secid.upper(),
            "intent": "BUY_CHECK",
            "portfolio_name": portfolio,
            "news_score": news_score,
            "intended_cash_rub": intended_cash_rub,
        }
        if news_confidence is not None:
            payload["news_confidence"] = news_confidence
        if portfolio_state:
            payload["portfolio"] = portfolio_state
        if current_position:
            payload["position"] = current_position

        try:
            data = self._post_advice(payload)
            data["source"] = "tech_advisor"
            if news_reason and "reasons" in data:
                data["reasons"] = [news_reason] + list(data.get("reasons", []))[:4]
            return data
        except Exception as e:
            log.warning(f"Tech advisor BUY_CHECK {secid} failed: {e}")
            denied = dict(BUY_DENIED)
            denied["secid"] = secid.upper()
            denied["error"] = str(e)
            return denied

    def exit_check(
        self,
        secid: str,
        portfolio: str,
        portfolio_state: dict | None = None,
        current_position: dict | None = None,
    ) -> dict:
        payload: dict[str, Any] = {
            "secid": secid.upper(),
            "intent": "EXIT_CHECK",
            "portfolio_name": portfolio,
        }
        if portfolio_state:
            payload["portfolio"] = portfolio_state
        if current_position:
            payload["position"] = current_position

        try:
            data = self._post_advice(payload)
            data["source"] = "tech_advisor"
            return data
        except Exception as e:
            log.warning(f"Tech advisor EXIT_CHECK {secid} failed: {e}")
            hold = dict(EXIT_HOLD)
            hold["secid"] = secid.upper()
            hold["error"] = str(e)
            return hold

    def get_recommendations(self) -> dict[str, dict]:
        try:
            resp = requests.get(
                f"{self.base_url}/recommendations",
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                items = data
            else:
                items = data.get("items", data.get("recommendations", []))
            return _index_recommendations(items)
        except Exception as e:
            log.warning(f"Tech advisor recommendations failed: {e}")
            return {}

    def get_features(self, secid: str, live: bool | None = None) -> dict:
        use_live = live if live is not None else config.AGENT_USE_LIVE_FEATURES
        params = {"live": 1} if use_live else {}
        try:
            resp = requests.get(
                f"{self.base_url}/features/{secid.upper()}",
                params=params,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            log.warning(f"Tech advisor features for {secid} failed: {e}")
            return {
                "secid": secid.upper(),
                "features": {},
                "timeframes": {},
                "bars_compact": {},
                "data_quality": {"stale": True},
            }

    def get_features_batch(self, secids: list[str], live: bool | None = None) -> dict[str, dict]:
        use_live = live if live is not None else config.AGENT_USE_LIVE_FEATURES
        keys = [s.upper() for s in secids]
        if not keys:
            return {}
        chunk_size = max(1, int(getattr(config, "TECH_FEATURES_BATCH_CHUNK", 5) or 5))
        out: dict[str, dict] = {}
        try:
            for i in range(0, len(keys), chunk_size):
                chunk = keys[i : i + chunk_size]
                batch_timeout = max(self.timeout, 30.0, 12.0 * len(chunk))
                resp = requests.get(
                    f"{self.base_url}/features/batch",
                    params={
                        "secids": ",".join(chunk),
                        "live": 1 if use_live else 0,
                    },
                    timeout=batch_timeout,
                )
                resp.raise_for_status()
                items = (resp.json().get("items") or {})
                for key in chunk:
                    out[key] = items.get(key) or self.get_features(key, live=use_live)
            return out
        except Exception as e:
            log.warning(f"Tech advisor batch features failed: {e}, falling back to sequential")
            for key in keys:
                out[key] = self.get_features(key, live=use_live)
            return out

    def get_candles(
        self,
        secid: str,
        interval: int = 10,
        trading_days: int = 10,
        limit: int = 500,
    ) -> dict:
        try:
            resp = requests.get(
                f"{self.base_url}/candles/{secid.upper()}",
                params={
                    "interval": interval,
                    "trading_days": trading_days,
                    "limit": limit,
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            log.warning(f"Tech advisor candles for {secid} failed: {e}")
            return {"secid": secid.upper(), "candles": [], "count": 0}

    def get_market_context(self, timeout: float | None = None) -> dict:
        req_timeout = timeout if timeout is not None else self.timeout
        try:
            resp = requests.get(
                f"{self.base_url}/market/context",
                timeout=req_timeout,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            log.warning(f"Tech advisor market context failed: {e}")
            return {}


def _index_recommendations(items: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for item in items:
        secid = (item.get("secid") or item.get("ticker") or "").upper()
        if secid:
            out[secid] = item
    return out
