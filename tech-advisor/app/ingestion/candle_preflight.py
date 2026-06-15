"""Candle coverage checks for ingestion preflight."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Set

from app.config import Settings
from app.storage.repository import Repository


@dataclass
class CoverageReport:
    ok: bool
    sparse_tickers: List[str]
    shortfalls: Dict[str, Dict[str, int]]


def read_preflight_status(repo: Repository) -> Dict[str, Any]:
    try:
        from app.config import get_settings

        settings = get_settings()
        report = assess_coverage(repo, settings)
        return {
            "ok": report.ok,
            "status": "ok" if report.ok else "sparse",
            "message": f"sparse={len(report.sparse_tickers)}",
        }
    except Exception as exc:
        return {"ok": True, "status": "unknown", "message": str(exc)}


def assess_coverage(repo: Repository, settings: Settings) -> CoverageReport:
    sparse: List[str] = []
    shortfalls: Dict[str, Dict[str, int]] = {}
    for secid in settings.universe:
        df = repo.get_intraday_candles_df(secid, limit=50, interval_min=10)
        if df.empty or len(df) < 10:
            sparse.append(secid)
            shortfalls[secid] = {"10m": 10}
    return CoverageReport(ok=len(sparse) == 0, sparse_tickers=sparse, shortfalls=shortfalls)


def intervals_for_timeframes(timeframes: Set[str]) -> List[int]:
    mapping = {"1m": 1, "5m": 5, "10m": 10, "1h": 60, "4h": 240, "1d": 1440}
    out: List[int] = []
    for tf in timeframes:
        if tf in mapping:
            out.append(mapping[tf])
        elif tf.isdigit():
            out.append(int(tf))
    return sorted(set(out)) or [10]


def intervals_needing_refresh(repo: Repository, settings: Settings) -> List[int]:
    report = assess_coverage(repo, settings)
    if report.ok:
        return []
    return [iv for iv in settings.candle_intervals if iv != 1]


def tradestats_needing_refresh(repo: Repository, settings: Settings) -> List[str]:
    needs: List[str] = []
    for secid in settings.universe:
        age = repo.last_ingestion_age().get("tradestats")
        if age is None or age > 600:
            needs.append(secid)
    return needs
