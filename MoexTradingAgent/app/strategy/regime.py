"""Market regime from universe intraday candles (breadth + equal-weight trend)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional

import pandas as pd

MSK = timezone(timedelta(hours=3))


@dataclass(frozen=True)
class DayRegime:
    trade_date: date
    label: str
    allow_new_longs: bool
    score_threshold_bonus: float
    min_trend_score: float
    breadth_below_vwap: float
    market_above_ema: bool


class MarketRegimeCalculator:
    """Derive daily regime from universe 10m candles (proxy when IMOEX not stored)."""

    def __init__(
        self,
        frames: Dict[str, pd.DataFrame],
        *,
        ema_days: int = 21,
        breadth_bear_pct: float = 0.60,
        score_bonus_bear: float = 5.0,
        min_trend_bear: float = 14.0,
        block_new_longs_bear: bool = False,
    ) -> None:
        self.frames = frames
        self.ema_days = ema_days
        self.breadth_bear_pct = breadth_bear_pct
        self.score_bonus_bear = score_bonus_bear
        self.min_trend_bear = min_trend_bear
        self.block_new_longs_bear = block_new_longs_bear
        self._daily_closes = self._build_daily_index_closes()
        self._cache: Dict[date, DayRegime] = {}

    def _build_daily_index_closes(self) -> pd.Series:
        """Equal-weight mean close per calendar day across universe."""
        daily: Dict[date, List[float]] = {}
        for df in self.frames.values():
            if df.empty or "begin" not in df.columns or "close" not in df.columns:
                continue
            tmp = df.copy()
            tmp["day"] = pd.to_datetime(tmp["begin"]).dt.date
            for day, grp in tmp.groupby("day"):
                daily.setdefault(day, []).append(float(grp["close"].iloc[-1]))
        if not daily:
            return pd.Series(dtype=float)
        rows = {d: sum(v) / len(v) for d, v in daily.items()}
        s = pd.Series(rows).sort_index()
        return s

    def regime_for_day(self, trade_date: date) -> DayRegime:
        if trade_date in self._cache:
            return self._cache[trade_date]

        breadth = self._breadth_below_vwap(trade_date)
        above_ema = self._market_above_ema(trade_date)
        bear = (not above_ema) or breadth >= self.breadth_bear_pct

        if bear:
            label = "bear"
            bonus = self.score_bonus_bear
            min_trend = self.min_trend_bear
            allow = not self.block_new_longs_bear
        else:
            label = "bull"
            bonus = 0.0
            min_trend = 0.0
            allow = True

        reg = DayRegime(
            trade_date=trade_date,
            label=label,
            allow_new_longs=allow,
            score_threshold_bonus=bonus,
            min_trend_score=min_trend,
            breadth_below_vwap=breadth,
            market_above_ema=above_ema,
        )
        self._cache[trade_date] = reg
        return reg

    def _market_above_ema(self, trade_date: date) -> bool:
        s = self._daily_closes
        if s.empty or trade_date not in s.index:
            return True
        hist = s.loc[:trade_date]
        if len(hist) < self.ema_days + 1:
            return True
        ema = hist.ewm(span=self.ema_days, adjust=False).mean().iloc[-1]
        return float(hist.iloc[-1]) >= float(ema)

    def _breadth_below_vwap(self, trade_date: date) -> float:
        """Share of tickers with last intraday close below session VWAP on ``trade_date``."""
        below = 0
        total = 0
        day_start = datetime.combine(trade_date, time(10, 0), tzinfo=MSK)
        day_end = datetime.combine(trade_date, time(23, 59), tzinfo=MSK)

        for df in self.frames.values():
            if df.empty:
                continue
            tmp = df.copy()
            tmp["ts"] = pd.to_datetime(tmp["begin"])
            if tmp["ts"].dt.tz is None:
                tmp["ts"] = tmp["ts"].dt.tz_localize(MSK)
            day = tmp[(tmp["ts"] >= day_start) & (tmp["ts"] <= day_end)]
            if day.empty or "close" not in day.columns:
                continue
            close = day["close"].astype(float)
            vol = day["volume"].astype(float) if "volume" in day.columns else pd.Series([1.0] * len(day))
            vwap = (close * vol).sum() / vol.sum() if vol.sum() > 0 else float(close.iloc[-1])
            last = float(close.iloc[-1])
            total += 1
            if last < vwap:
                below += 1
        if total == 0:
            return 0.0
        return below / total
