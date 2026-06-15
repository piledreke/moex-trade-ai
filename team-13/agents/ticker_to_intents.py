"""Convert ticker analyst decisions to trade intents (fast path)."""

from __future__ import annotations

import uuid

import config
from agents.schemas import PortfolioAgentDecision, TickerAgentDecision, TradeIntent
from portfolio_state import is_long_position, is_short_position

_ACTIONABLE = frozenset(
    {"BUY", "ADD", "TRIM", "EXIT", "SHORT", "ADD_SHORT", "COVER", "TRIM_SHORT"}
)


def ticker_decisions_to_portfolio(
    ticker_decisions: list[TickerAgentDecision],
    portfolio_state: dict,
    *,
    comment: str = "Fast path — portfolio manager skipped",
) -> PortfolioAgentDecision:
    positions = portfolio_state.get("positions", {})
    allow_buys = portfolio_state.get("_allow_buys", True)
    allow_shorts = portfolio_state.get("_allow_shorts", False)
    intents: list[TradeIntent] = []
    skipped: list[dict] = []

    for td in ticker_decisions:
        if td.action not in _ACTIONABLE:
            continue
        pos = positions.get(td.secid.upper(), {})
        if td.action in ("TRIM", "EXIT") and not is_long_position(pos):
            skipped.append({"secid": td.secid, "reason": "no long to sell"})
            continue
        if td.action in ("COVER", "TRIM_SHORT") and not is_short_position(pos):
            skipped.append({"secid": td.secid, "reason": "no short to cover"})
            continue
        if td.action in ("BUY", "ADD") and not allow_buys:
            skipped.append({"secid": td.secid, "reason": "buys blocked"})
            continue
        if td.action in ("SHORT", "ADD_SHORT") and not allow_shorts:
            skipped.append({"secid": td.secid, "reason": "shorts blocked"})
            continue
        if td.action in ("BUY", "ADD", "SHORT", "ADD_SHORT"):
            if not td.desired_cash_rub or td.desired_cash_rub < config.MIN_ORDER_CASH_RUB:
                skipped.append({"secid": td.secid, "reason": "missing or sub-min cash"})
                continue
        if td.action in ("TRIM", "EXIT", "COVER", "TRIM_SHORT"):
            qty = td.desired_quantity or int(pos.get("quantity", 0) or 0)
            if qty <= 0:
                skipped.append({"secid": td.secid, "reason": "missing quantity"})
                continue
            intents.append(
                TradeIntent(
                    intent_id=uuid.uuid4().hex[:16],
                    secid=td.secid,
                    action=td.action,
                    quantity=qty,
                    priority=td.urgency,
                    reasoning=td.thesis,
                    source_agent_thesis=td.thesis,
                    expected_target_move_pct=td.expected_target_move_pct,
                    expected_stop_loss_pct=td.expected_stop_loss_pct,
                    expected_net_pnl_pct=td.expected_net_pnl_pct,
                    win_probability=td.win_probability,
                )
            )
            continue
        intents.append(
            TradeIntent(
                intent_id=uuid.uuid4().hex[:16],
                secid=td.secid,
                action=td.action,
                cash_rub=td.desired_cash_rub,
                priority=td.urgency,
                reasoning=td.thesis,
                source_agent_thesis=td.thesis,
                expected_target_move_pct=td.expected_target_move_pct,
                expected_stop_loss_pct=td.expected_stop_loss_pct,
                expected_net_pnl_pct=td.expected_net_pnl_pct,
                win_probability=td.win_probability,
            )
        )

    intents.sort(
        key=lambda x: (
            0 if x.action in ("EXIT", "TRIM", "COVER", "TRIM_SHORT") else 1,
            float(x.expected_net_pnl_pct or 0),
            {"HIGH": 3, "MEDIUM": 2, "LOW": 1}.get(x.priority, 1),
        ),
        reverse=True,
    )
    return PortfolioAgentDecision(
        decisions=intents[: config.MAX_TRADES_PER_CYCLE],
        skipped_opportunities=skipped,
        portfolio_comment=comment,
    )
