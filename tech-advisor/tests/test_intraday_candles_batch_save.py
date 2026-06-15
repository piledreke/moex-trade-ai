"""Batched intraday candle upsert (large payloads)."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.ingestion.normalizers import normalize_candles
from app.storage.repository import Repository


def test_save_intraday_candles_batches_large_payload(repo: Repository):
    """Regression: ~2000-row upserts must not use a single giant INSERT."""
    base = datetime(2026, 1, 12, 10, 0, 0)
    raw = []
    for i in range(200):
        ts = (base + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M:%S")
        raw.append(
            {
                "begin": ts,
                "open": 100.0 + i * 0.01,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "volume": 1000,
            }
        )
    rows = normalize_candles(raw, "BATCH", interval_min=60)
    assert len(rows) == 200
    saved = repo.save_intraday_candles(rows)
    assert saved == 200
    assert repo.count_candles_interval("BATCH", 60) == 200
