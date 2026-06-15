"""Aggregate market-wide context for agents (regime, calendar, HI2 breadth)."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

import pandas as pd

from app.calendar.trading_calendar import TradingCalendarService
from app.clients.moex_client import MoexClient
from app.config import Settings, get_settings
from app.features.giga_momentum import compute_giga_momentum_ranks
from app.storage.repository import Repository
from app.strategy.regime import MarketRegimeCalculator
from app.utils.time import msk_today, now_msk


def build_market_context(
    repo: Repository,
    settings: Optional[Settings] = None,
    calendar: Optional[TradingCalendarService] = None,
) -> Dict[str, Any]:
    settings = settings or get_settings()
    calendar = calendar or TradingCalendarService(repo, MoexClient(settings), settings)
    calendar.ensure_synced()
    today = msk_today()

    frames: Dict[str, pd.DataFrame] = {}
    returns: List[float] = []
    hi2_high = 0
    for secid in settings.universe:
        df = repo.get_intraday_candles_df(secid, limit=500, interval_min=10)
        if not df.empty:
            frames[secid] = df
            if "close" in df.columns and len(df) >= 2:
                c = df["close"].astype(float)
                ret = (c.iloc[-1] - c.iloc[0]) / c.iloc[0] * 100
                returns.append(float(ret))
        hi2 = repo.get_latest_hi2(secid)
        for v in hi2.values():
            try:
                if float(v) > 1500:
                    hi2_high += 1
            except (TypeError, ValueError):
                continue

    regime_calc = MarketRegimeCalculator(frames)
    regime = regime_calc.regime_for_day(today)
    avg_return = sum(returns) / len(returns) if returns else 0.0

    now = now_msk()
    hours = calendar.market_hours_for_date(today)
    if hours is None:
        session_open = False
    else:
        cur_min = now.hour * 60 + now.minute
        session_open = (
            calendar.is_trading_day(today)
            and hours.open_minutes() <= cur_min <= hours.close_minutes()
        )

    giga_momentum: Dict[str, Dict[str, Any]] = {}
    if settings.enable_giga_daily:
        try:
            date_key = today.isoformat()
            for secid in settings.universe:
                cached = repo.get_giga_momentum_rank(secid, date_key)
                if cached:
                    cached["universe_size"] = len(settings.universe)
                    giga_momentum[secid.upper()] = cached
            if len(giga_momentum) < len(settings.universe) // 2:
                giga_momentum = compute_giga_momentum_ranks(
                    repo, settings.universe, tradedate=date_key
                )
        except Exception:
            giga_momentum = {}

    return {
        "date": today.isoformat(),
        "session_open": session_open,
        "is_trading_day": calendar.is_trading_day(today),
        "session_kind": hours.session_kind if hours else "closed",
        "regime_label": regime.label,
        "regime_allow_new_longs": regime.allow_new_longs,
        "breadth_below_vwap": round(regime.breadth_below_vwap, 3),
        "market_above_ema": regime.market_above_ema,
        "universe_avg_return_pct": round(avg_return, 3),
        "hi2_elevated_tickers": hi2_high,
        "universe_size": len(settings.universe),
        "giga_momentum": giga_momentum,
        "updated_at": now.isoformat(),
    }
