"""Layered user messages for Polza (static system + semi-static + dynamic tail)."""

from __future__ import annotations

import json
from typing import Any

from agents.schemas import TickerDossier


def build_ticker_analyst_user_content(
    dossier: TickerDossier,
    risk_envelope: dict[str, Any],
    market_context_summary: dict[str, Any] | None,
) -> str:
    cm = dossier.consolidated_memory or {}
    semi_static = {
        "consolidated_memory": cm,
        "active_phase": cm.get("active_phase", "FLAT"),
        "market_context_summary": market_context_summary or {},
    }
    dynamic = {
        "dossier": dossier.model_dump(mode="json"),
        "risk_envelope": risk_envelope,
    }
    return (
        "SEMI_STATIC_CONTEXT (memory / phase — changes slowly):\n"
        f"{json.dumps(semi_static, ensure_ascii=False, default=str)}\n\n"
        "DYNAMIC_CONTEXT (prices, flow, wake — current cycle):\n"
        f"{json.dumps(dynamic, ensure_ascii=False, default=str)}"
    )


def build_portfolio_manager_user_content(payload: dict[str, Any]) -> str:
    tickers = payload.get("ticker_decisions") or []
    semi = {
        "ticker_summaries": [
            {
                "secid": t.get("secid"),
                "action": t.get("action"),
                "force_entry_required": (
                    (t.get("entry_defer_context") or {}).get("force_entry_required")
                ),
                "preferred_entry_price": t.get("preferred_entry_price"),
            }
            for t in tickers
        ],
        "daily_trade_context": payload.get("daily_trade_context"),
    }
    return (
        "SEMI_STATIC_CONTEXT:\n"
        f"{json.dumps(semi, ensure_ascii=False, default=str)}\n\n"
        "DYNAMIC_CONTEXT:\n"
        f"{json.dumps(payload, ensure_ascii=False, default=str)}"
    )
