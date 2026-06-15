"""Alert and wake-event type constants."""

from __future__ import annotations

ALERT_TYPES = frozenset(
    {
        "BUY_PULLBACK_ZONE",
        "BUY_BREAKOUT_ZONE",
        "VWAP_RECLAIM",
        "SPREAD_NORMALIZED",
        "VOLUME_CONFIRMATION",
        "STOP_ZONE",
        "TAKE_PROFIT_ZONE",
        "TRAILING_PROFIT_PROTECTION",
        "BREAKDOWN_BELOW_VWAP",
        "SELL_PRESSURE_ALERT",
        "SHORT_WATCH",
        "COVER_PRESSURE",
        "SUPER_NEWS_WAKEUP",
        "MEGA_ALERT_WAKEUP",
        "FLOW_REVERSAL",
        "LIQUIDITY_EVENT",
        "ANOMALY_CLUSTER",
        "TIME_RECHECK",
    }
)

ALERT_DIRECTIONS = frozenset(
    {
        "BUY_WATCH",
        "EXIT_WATCH",
        "SHORT_WATCH",
        "COVER_PRESSURE",
        "RECHECK",
        "NEWS_WAKEUP",
        "RISK_WAKEUP",
    }
)

WAKE_EVENT_TYPES = frozenset(
    {
        "PRICE_ALERT_TRIGGERED",
        "NEWS_SUPER_SIGNAL",
        "MEGA_ALERT_TRIGGERED",
        "POSITION_RISK_TRIGGERED",
        "SCHEDULED_REVIEW",
        "TECH_ANOMALY_TRIGGERED",
        "IMMEDIATE_BUY_RECHECK",
        "IMMEDIATE_SELL_RECHECK",
    }
)

PRICE_ZONE_ALERT_TYPES = frozenset(
    {
        "BUY_PULLBACK_ZONE",
        "BUY_BREAKOUT_ZONE",
        "STOP_ZONE",
        "TAKE_PROFIT_ZONE",
        "TRAILING_PROFIT_PROTECTION",
    }
)

MEGA_ALERT_TYPES = frozenset(
    {
        "vol_b_99_9_pctl",
        "vol_s_99_9_pctl",
        "vol_b_max",
        "vol_s_max",
        "pr_change_99_9_pctl",
        "pr_change_99_9_pctl-",
        "pr_change_max",
        "pr_change_min",
        "pr_high_max",
        "pr_low_min",
        "net_vol_99_9_pctl",
        "net_vol_99_9_pctl-",
    }
)

MEGA_ALERT_TIER1 = frozenset(
    {
        "pr_change_max",
        "pr_change_min",
        "pr_high_max",
        "pr_low_min",
    }
)

MEGA_ALERT_TIER2 = MEGA_ALERT_TYPES - MEGA_ALERT_TIER1

SUPER_NEWS_SIGNALS = frozenset({"STRONG_POSITIVE", "STRONG_NEGATIVE"})


def mega_alert_tier(alert_type: str) -> str:
    if alert_type in MEGA_ALERT_TIER1:
        return "immediate"
    return "buffer"
