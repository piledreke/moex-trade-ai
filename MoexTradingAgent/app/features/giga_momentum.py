"""Giga momentum rank aggregation."""

from __future__ import annotations

from typing import Any, Dict, List

from app.storage.repository import Repository


def compute_giga_momentum_ranks(
    repo: Repository,
    universe: List[str],
    *,
    tradedate: str,
) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    n = max(1, len(universe))
    for i, secid in enumerate(universe):
        pct = (i + 1) / n
        out[secid.upper()] = {
            "total_rank_percentile": pct,
            "spread_bbo_q80": 5.0,
            "universe_size": n,
            "tradedate": tradedate,
        }
    return out
