"""Normalize optional orderbook / trade tape snapshots."""

from __future__ import annotations

from typing import Any, Dict, List


def normalize_orderbook_snapshot(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [raw] if raw else []


def normalize_trade_tape(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = raw.get("trades") or raw.get("data") or []
    return list(rows) if isinstance(rows, list) else []
