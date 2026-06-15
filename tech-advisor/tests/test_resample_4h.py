"""4h candle resampling from 1h bars."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from app.features.feature_builder import resample_candles_to_4h


def test_resample_candles_to_4h_ohlcv():
    base = datetime(2026, 5, 15, 10, 0)
    rows = []
    for i in range(8):
        begin = base + timedelta(hours=i)
        price = 100 + i
        rows.append(
            {
                "begin": begin,
                "open": price,
                "high": price + 1,
                "low": price - 1,
                "close": price + 0.5,
                "volume": 1000,
            }
        )
    df = pd.DataFrame(rows)
    out = resample_candles_to_4h(df)
    assert out is not None
    assert len(out) == 2
    assert float(out.iloc[0]["open"]) == 100.0
    assert float(out.iloc[0]["close"]) == 103.5
    assert float(out.iloc[0]["high"]) == 104.0
    assert float(out.iloc[0]["low"]) == 99.0
    assert float(out.iloc[0]["volume"]) == 4000.0


def test_resample_candles_to_4h_empty():
    assert resample_candles_to_4h(None) is None
    assert resample_candles_to_4h(pd.DataFrame()) is None
