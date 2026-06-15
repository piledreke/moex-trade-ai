"""FeatureBuilder compact bar output tests."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from app.features.feature_builder import FeatureBuilder
from prompt_framework.bars_config import parse_bars_by_timeframe


def test_compact_bars_mix_full_and_close_only():
    fb = FeatureBuilder(
        None,  # type: ignore[arg-type]
        bars_by_tf=parse_bars_by_timeframe("1d:30"),
        full_tail=2,
    )
    rows = []
    base = datetime(2026, 1, 1)
    for i in range(5):
        rows.append(
            {
                "begin": base + timedelta(days=i),
                "open": 100 + i,
                "high": 101 + i,
                "low": 99 + i,
                "close": 100.5 + i,
                "volume": 1000,
            }
        )
    df = pd.DataFrame(rows)
    out = fb._compact_bars_from_candles(df, "1d")
    assert len(out) == 5
    assert len(out[0]) == 2
    assert len(out[-1]) == 6
