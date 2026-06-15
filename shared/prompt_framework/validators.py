"""Post-validation after Pydantic parse."""

from __future__ import annotations

from typing import Any, Mapping, Sequence, Set

from prompt_framework.schemas.news import CompositePostAnalysisV2, TickerExtractOutput
from prompt_framework.schemas.tech import LLMAdvisorAdjustment
from prompt_framework.schemas.trader import LLMDecision, LLMRankOutput


def filter_universe_tickers(tickers: Sequence[str], universe: Set[str]) -> list[str]:
    return [t.upper() for t in tickers if t.upper() in universe]


def post_validate_composite(
    parsed: CompositePostAnalysisV2,
    universe: Set[str],
) -> CompositePostAnalysisV2:
    tickers = filter_universe_tickers(parsed.tickers, universe)
    signals = []
    for sig in parsed.signals:
        t = sig.ticker.upper()
        if t and t in universe:
            signals.append(sig)
    per_ticker = [p for p in parsed.per_ticker_sentiment if p.ticker in universe]
    return parsed.model_copy(
        update={"tickers": tickers, "signals": signals, "per_ticker_sentiment": per_ticker}
    )


def post_validate_ticker_extract(
    parsed: TickerExtractOutput,
    universe: Set[str],
    min_confidence: float = 0.35,
) -> TickerExtractOutput:
    kept = []
    for item in parsed.tickers:
        t = str(item.get("ticker", "")).upper()
        conf = float(item.get("confidence", 0))
        if t in universe and conf >= min_confidence:
            kept.append({"ticker": t, "confidence": conf})
    return parsed.model_copy(update={"tickers": kept})


def post_validate_ranker(
    parsed: LLMRankOutput,
    allowed_map: Mapping[str, Any],
    max_trades: int,
    portfolio_cash: float | None = None,
) -> list[LLMDecision]:
    """Return validated decisions; drop violations."""
    out: list[LLMDecision] = []
    for d in parsed.decisions:
        if len(out) >= max_trades:
            break
        action = d.action.upper()
        if action == "HOLD":
            continue
        if action == "SELL" and d.quantity < 0:
            continue
        base = allowed_map.get(d.decision_id)
        if base is None:
            continue
        base_ticker = getattr(base, "ticker", base.get("ticker") if isinstance(base, dict) else "")
        base_action = getattr(base, "action", base.get("action") if isinstance(base, dict) else "")
        max_qty = int(getattr(base, "quantity", base.get("quantity", 0) if isinstance(base, dict) else 0))
        max_cash = float(getattr(base, "cash_rub", base.get("cash_rub", 0) if isinstance(base, dict) else 0))

        if d.ticker.upper() != str(base_ticker).upper():
            continue
        if action != str(base_action).upper():
            continue
        qty = min(int(d.quantity), max_qty)
        cash = min(float(d.cash_rub), max_cash)
        if portfolio_cash is not None and action == "BUY" and cash > portfolio_cash:
            cash = portfolio_cash
        if qty <= 0 and action == "BUY":
            continue
        out.append(
            d.model_copy(
                update={
                    "action": str(base_action).upper(),
                    "ticker": str(base_ticker).upper(),
                    "quantity": qty,
                    "cash_rub": cash,
                }
            )
        )
    return out


def post_validate_advisor(
    parsed: LLMAdvisorAdjustment,
    *,
    hard_veto: bool,
) -> LLMAdvisorAdjustment:
    if hard_veto:
        return parsed.model_copy(update={"should_keep_hard_veto": True})
    return parsed
