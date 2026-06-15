"""Bar shortfall detection in data_quality."""

from __future__ import annotations

from app.features.feature_builder import FeatureBuilder
from prompt_framework.bars_config import parse_bars_by_timeframe


def test_bar_shortfall_quality_flags_under_target():
    fb = FeatureBuilder(
        None,  # type: ignore[arg-type]
        bars_by_tf=parse_bars_by_timeframe("4h:140,1d:30"),
    )
    dq = fb._bar_shortfall_quality(
        {
            "4h": [[f"t{i}", 100.0] for i in range(72)],
            "1d": [[f"d{i}", 100.0] for i in range(18)],
            "1h": [[f"h{i}", 100.0, 101, 99, 100.5, 1000] for i in range(120)],
        }
    )
    assert dq["bars_ok"] is False
    assert "4h" in dq["bar_shortfalls"]
    assert "1d" in dq["bar_shortfalls"]
    assert "1h" not in dq["bar_shortfalls"]
