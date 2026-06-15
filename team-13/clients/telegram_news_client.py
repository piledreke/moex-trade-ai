"""HTTP client for Telegram News Parser (BraveShamanBot)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

import requests

import config
from logger_setup import log


NEUTRAL_SIGNAL = {
    "ticker": "",
    "signal": "NEUTRAL",
    "confidence": 0.0,
    "weighted_sentiment": 0.0,
    "freshness_weighted_sentiment": 0.0,
    "posts_count": 0,
    "max_importance": 0.0,
    "top_items": [],
    "source": "neutral_fallback",
}


def _action_to_sentiment(action: str, confidence: float) -> str:
    action = (action or "NONE").upper()
    conf = confidence or 0.0
    strong_min = config.SUPER_NEWS_MIN_CONFIDENCE
    if action == "LONG":
        return "STRONG_POSITIVE" if conf >= strong_min else "POSITIVE"
    if action == "SHORT":
        return "STRONG_NEGATIVE" if conf >= strong_min else "NEGATIVE"
    if action == "HOLD":
        return "NEUTRAL"
    return "NEUTRAL"


def _aggregate_signals(items: list[dict]) -> dict[str, dict]:
    """Aggregate per-ticker rows from /signals/recent into decision-engine format."""
    by_ticker: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        ticker = (item.get("ticker") or "").upper()
        if not ticker:
            continue
        by_ticker[ticker].append(item)

    result: dict[str, dict] = {}
    for ticker, rows in by_ticker.items():
        long_w = short_w = hold_w = 0.0
        conf_sum = 0.0
        max_imp = 0.0
        top_items: list[dict] = []

        for row in rows:
            action = (row.get("action") or "NONE").upper()
            conf = float(row.get("confidence") or 0.5)
            rep = float(row.get("reputation_score") or 1.0)
            weight = max(0.1, conf * rep)
            conf_sum += conf
            max_imp = max(max_imp, conf)

            if action == "LONG":
                long_w += weight
            elif action == "SHORT":
                short_w += weight
            elif action == "HOLD":
                hold_w += weight

            top_items.append(
                {
                    "action": action,
                    "confidence": conf,
                    "excerpt": (row.get("excerpt") or row.get("final_llm_summary") or "")[:200],
                    "channel": row.get("channel_name"),
                    "timestamp": row.get("timestamp"),
                }
            )

        total = long_w + short_w + hold_w
        if total <= 0:
            signal = "NEUTRAL"
            weighted = 0.0
        else:
            weighted = (long_w - short_w) / total
            dominance = config.NEWS_SIGNAL_DOMINANCE_RATIO
            if long_w > short_w * dominance and long_w > hold_w:
                signal = _action_to_sentiment("LONG", conf_sum / max(len(rows), 1))
            elif short_w > long_w * dominance and short_w > hold_w:
                signal = _action_to_sentiment("SHORT", conf_sum / max(len(rows), 1))
            elif long_w > 0 and short_w > 0:
                signal = "MIXED"
            else:
                signal = "NEUTRAL"

        avg_conf = conf_sum / len(rows) if rows else 0.0
        top_items.sort(key=lambda x: x.get("confidence", 0), reverse=True)
        latest_post_at = None
        for item in top_items:
            ts = item.get("timestamp")
            if ts and (latest_post_at is None or str(ts) > str(latest_post_at)):
                latest_post_at = ts

        result[ticker] = {
            "ticker": ticker,
            "signal": signal,
            "confidence": round(min(1.0, avg_conf), 3),
            "weighted_sentiment": round(weighted, 3),
            "freshness_weighted_sentiment": round(weighted, 3),
            "posts_count": len(rows),
            "max_importance": round(max_imp, 3),
            "latest_post_at": latest_post_at,
            "top_items": top_items[:5],
            "source": "telegram_parser",
        }

    return result


class TelegramNewsClient:
    def __init__(self, base_url: str, timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def health(self, timeout: float | None = None) -> dict:
        req_timeout = timeout if timeout is not None else self.timeout
        try:
            resp = requests.get(f"{self.base_url}/health", timeout=req_timeout)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            log.warning(f"Telegram news health check failed: {e}")
            return {"status": "error", "error": str(e)}

    def _fetch_recent_raw(self, hours: int, ticker: str | None = None) -> list[dict]:
        params: dict[str, Any] = {"hours": hours, "limit": 200}
        if ticker:
            params["ticker"] = ticker.upper()
        paths = ["/signals/all", "/signals/recent"]
        last_err: Exception | None = None
        for path in paths:
            try:
                resp = requests.get(
                    f"{self.base_url}{path}",
                    params=params,
                    timeout=self.timeout,
                )
                if resp.status_code == 404 and path == "/signals/all":
                    continue
                resp.raise_for_status()
                data = resp.json()
                if isinstance(data, list):
                    return data
                return data.get("items", data.get("signals", []))
            except Exception as e:
                last_err = e
        if last_err:
            raise last_err
        return []

    def get_signal(self, ticker: str, hours: int = 3) -> dict:
        try:
            items = self._fetch_recent_raw(hours, ticker=ticker)
            aggregated = _aggregate_signals(items)
            return aggregated.get(
                ticker.upper(),
                {**NEUTRAL_SIGNAL, "ticker": ticker.upper()},
            )
        except Exception as e:
            log.warning(f"Telegram news signal for {ticker} failed: {e}")
            return {**NEUTRAL_SIGNAL, "ticker": ticker.upper(), "error": str(e)}

    def get_all_signals(self, hours: int = 3) -> dict[str, dict]:
        try:
            items = self._fetch_recent_raw(hours)
            return _aggregate_signals(items)
        except Exception as e:
            log.warning(f"Telegram news get_all_signals failed: {e}")
            return {}

    def get_all_signals_list(self, hours: int = 3) -> list[dict]:
        return list(self.get_all_signals(hours).values())

    def get_recent_news(self, ticker: str, hours: int = 3) -> list[dict]:
        try:
            resp = requests.get(
                f"{self.base_url}/news/recent",
                params={"ticker": ticker.upper(), "hours": hours, "limit": 20},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                return data
            return data.get("items", [])
        except Exception as e:
            log.warning(f"Telegram news recent for {ticker} failed: {e}")
            return []
