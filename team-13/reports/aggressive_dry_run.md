# Aggressive DRY_RUN pilot

Generated: 2026-05-21T02:32:36.514928+03:00

## Config snapshot

- ENABLE_AGGRESSIVE_INTRADAY: True
- DRY_RUN: True
- HARD_DAILY_TRADE_LIMIT: 180
- MAX_TRADES_PER_CYCLE: 6
- MIN_ORDER_CASH_RUB: 100000.0
- MAX_SINGLE_ORDER_PCT: 0.15

## Next steps

1. Run live stack with `PILOT_ENV_FILE=.env.aggressive` and `DRY_RUN=true`.
2. Monitor `/api/aggressive_metrics` on dashboard.
3. Review RiskGovernor rejections in ledger `risk_validation` table.

