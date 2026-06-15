"""Historical backtester with synchronized portfolio, regime filter, and tiered exits."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.config import Settings, get_settings
from app.features.feature_builder import FeatureBundle, FeatureBuilder
from app.logging_config import get_logger
from app.storage.repository import Repository
from app.strategy.backtest_policy import BacktestPolicy, ExitParams
from app.strategy.regime import DayRegime, MarketRegimeCalculator
from app.strategy.scoring import ScoreBreakdown, TechnicalScorer

_LOG = get_logger(__name__)
MSK = timezone(timedelta(hours=3))


@dataclass
class Trade:
    secid: str
    entry_time: datetime
    entry_price: float
    exit_time: Optional[datetime] = None
    exit_price: Optional[float] = None
    pnl_pct: Optional[float] = None
    pnl_rub: Optional[float] = None
    gross_pnl_rub: Optional[float] = None
    commission_total_rub: Optional[float] = None
    net_pnl_rub: Optional[float] = None
    score_at_entry: float = 0.0
    confidence_at_entry: float = 0.0
    bars_held: int = 0
    exit_reason: str = ""
    regime_label: str = ""


@dataclass
class OpenPosition:
    trade: Trade
    entry_bar_ts: datetime
    peak_ret_pct: float = 0.0


@dataclass
class BacktestResult:
    trades: List[Trade] = field(default_factory=list)
    total_return: float = 0.0
    max_drawdown: float = 0.0
    winrate: float = 0.0
    avg_trade_return: float = 0.0
    exposure: float = 0.0
    summary: Dict[str, Any] = field(default_factory=dict)


def _bar_ts(raw: Any) -> datetime:
    ts = pd.Timestamp(raw).to_pydatetime()
    if ts.tzinfo is None:
        return ts.replace(tzinfo=MSK)
    return ts.astimezone(MSK)


class Backtester:
    """Time-synchronized buy-only simulation on 10m candles."""

    def __init__(
        self,
        repo: Repository,
        settings: Optional[Settings] = None,
        policy: Optional[BacktestPolicy] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repo = repo
        self.policy = policy or BacktestPolicy.from_env()
        self.feature_builder = FeatureBuilder(repo)
        self.scorer = TechnicalScorer()
        self._algopack_tickers: Dict[str, bool] = {}

    def run(
        self,
        date_from: date,
        date_till: date,
        universe: Optional[Iterable[str]] = None,
        *,
        session_start: time = time(10, 0),
        session_end: time = time(18, 40),
        order_cash_rub: float = 25_000.0,
        initial_capital_rub: float = 1_000_000.0,
        max_open_positions: Optional[int] = None,
        trading_weekdays: tuple[int, ...] = (0, 1, 2, 3, 4),
        buy_score_threshold: Optional[float] = None,
        min_confidence_buy: Optional[float] = None,
    ) -> BacktestResult:
        universe = [u.upper() for u in (universe or self.settings.universe)]
        dt_from = datetime.combine(date_from, datetime.min.time())
        dt_till = datetime.combine(date_till, datetime.max.time())

        score_min = float(
            buy_score_threshold
            if buy_score_threshold is not None
            else self.policy.min_score_floor
        )
        conf_min = float(
            min_confidence_buy
            if min_confidence_buy is not None
            else self.settings.min_confidence_buy
        )
        max_pos = max_open_positions or self.policy.portfolio.max_open_positions

        frames: Dict[str, pd.DataFrame] = {}
        ts_maps: Dict[str, Dict[datetime, int]] = {}
        all_ts: set[datetime] = set()

        for secid in universe:
            df = self.repo.get_intraday_candles_df_range(
                secid, dt_from, dt_till, interval_min=10
            )
            if df.empty or "close" not in df.columns or len(df) < 20:
                continue
            df = df.reset_index(drop=True)
            frames[secid] = df
            ts_maps[secid] = {}
            for i in range(len(df)):
                bts = _bar_ts(df["begin"].iloc[i])
                ts_maps[secid][bts] = i
                all_ts.add(bts)
            if self.policy.use_algopack_features:
                self._algopack_tickers[secid] = self.repo.count_tradestats(secid) > 50

        if not frames:
            return BacktestResult(
                summary={
                    "trades": 0,
                    "period": f"{date_from} .. {date_till}",
                    "note": "no candle data",
                }
            )

        regime_calc = MarketRegimeCalculator(
            frames,
            ema_days=self.policy.regime.ema_lookback_days,
            breadth_bear_pct=self.policy.regime.breadth_bear_pct,
            score_bonus_bear=self.policy.regime.score_bonus_bear,
            min_trend_bear=self.policy.regime.min_trend_bear,
            block_new_longs_bear=self.policy.regime.block_new_longs_bear,
        )

        trades: List[Trade] = []
        open_positions: Dict[str, OpenPosition] = {}
        last_entry_ts: Dict[str, datetime] = {}
        entries_per_day: Dict[date, int] = {}
        day_regime_cache: Dict[date, DayRegime] = {}
        cash = float(initial_capital_rub)
        exposure_bars = 0
        total_bars = len(all_ts) * len(frames)

        for bar_ts in sorted(all_ts):
            trade_date = bar_ts.date()
            if trade_date not in day_regime_cache:
                day_regime_cache[trade_date] = regime_calc.regime_for_day(trade_date)
            regime = day_regime_cache[trade_date]

            # --- exits ---
            for secid in list(open_positions.keys()):
                if bar_ts not in ts_maps.get(secid, {}):
                    continue
                i = ts_maps[secid][bar_ts]
                close = float(frames[secid]["close"].iloc[i])
                pos = open_positions[secid]
                entry_i = ts_maps[secid].get(pos.entry_bar_ts, 0)
                bars_held = i - entry_i
                exposure_bars += 1

                params = self.policy.exit.for_score(pos.trade.score_at_entry)
                reason, ret_pct = self._check_exit(pos, close, bars_held, params)
                if reason:
                    self._close_trade(
                        pos.trade,
                        bar_ts,
                        close,
                        ret_pct,
                        bars_held,
                        reason,
                        order_cash_rub,
                    )
                    cash += order_cash_rub + pos.trade.pnl_rub
                    trades.append(pos.trade)
                    del open_positions[secid]

            if not self._in_session(bar_ts, session_start, session_end, trading_weekdays):
                continue
            if not self.policy.portfolio.in_entry_window(bar_ts):
                continue
            if self.policy.regime.enabled and not regime.allow_new_longs:
                continue
            if entries_per_day.get(trade_date, 0) >= self.policy.portfolio.max_new_entries_per_day:
                continue
            if len(open_positions) >= max_pos:
                continue
            if cash < order_cash_rub * 1.05:
                continue

            score_gate = score_min + (
                regime.score_threshold_bonus if self.policy.regime.enabled else 0.0
            )
            min_trend = regime.min_trend_score if self.policy.regime.enabled else 0.0

            candidates: List[Tuple[float, str, int, ScoreBreakdown, FeatureBundle]] = []
            for secid in universe:
                if secid in open_positions:
                    continue
                if bar_ts not in ts_maps.get(secid, {}):
                    continue
                if not self.policy.portfolio.cooldown_bars_ok(
                    last_entry_ts.get(secid), bar_ts
                ):
                    continue

                i = ts_maps[secid][bar_ts]
                bundle = self._build_bundle(secid, frames[secid], i, bar_ts)
                breakdown = self.scorer.score(bundle)
                if breakdown.technical_score < score_gate:
                    continue
                if breakdown.confidence < conf_min:
                    continue
                if min_trend > 0 and breakdown.trend_score < min_trend:
                    continue
                candidates.append(
                    (breakdown.technical_score, secid, i, breakdown, bundle)
                )

            candidates.sort(key=lambda x: x[0], reverse=True)
            slots = self.policy.portfolio.max_new_entries_per_day - entries_per_day.get(
                trade_date, 0
            )
            for score, secid, i, breakdown, _bundle in candidates:
                if slots <= 0:
                    break
                if len(open_positions) >= max_pos:
                    break
                if cash < order_cash_rub * 1.05:
                    break

                close = float(frames[secid]["close"].iloc[i])
                cash -= order_cash_rub
                trade = Trade(
                    secid=secid,
                    entry_time=bar_ts,
                    entry_price=close,
                    score_at_entry=breakdown.technical_score,
                    confidence_at_entry=breakdown.confidence,
                    regime_label=regime.label,
                )
                open_positions[secid] = OpenPosition(
                    trade=trade, entry_bar_ts=bar_ts, peak_ret_pct=0.0
                )
                last_entry_ts[secid] = bar_ts
                entries_per_day[trade_date] = entries_per_day.get(trade_date, 0) + 1
                slots -= 1

        # force-close open at last available bar per ticker
        for secid, pos in list(open_positions.items()):
            df = frames.get(secid)
            if df is None or df.empty:
                continue
            i = len(df) - 1
            close = float(df["close"].iloc[i])
            bar_end = _bar_ts(df["begin"].iloc[i])
            entry_i = ts_maps[secid].get(pos.entry_bar_ts, 0)
            ret_pct = (close - pos.trade.entry_price) / pos.trade.entry_price * 100.0
            self._close_trade(
                pos.trade,
                bar_end,
                close,
                ret_pct,
                i - entry_i,
                "eod_flat",
                order_cash_rub,
            )
            cash += order_cash_rub + pos.trade.pnl_rub
            trades.append(pos.trade)

        return self._summarize(
            trades,
            exposure_bars,
            total_bars,
            initial_capital_rub=initial_capital_rub,
            final_cash=cash,
            date_from=date_from,
            date_till=date_till,
            buy_score_threshold=score_min,
            min_confidence_buy=conf_min,
            regime_days=day_regime_cache,
            policy=self.policy,
        )

    def _build_bundle(
        self,
        secid: str,
        df: pd.DataFrame,
        bar_index: int,
        bar_ts: datetime,
    ) -> FeatureBundle:
        slice_df = df.iloc[: bar_index + 1]
        use_algopack = (
            self.policy.use_algopack_features
            and self._algopack_tickers.get(secid, False)
        )
        if use_algopack:
            try:
                return self.feature_builder.build_at(
                    secid, bar_ts, candles_df=slice_df
                )
            except Exception as exc:
                _LOG.warning(
                    "build_at_failed",
                    extra={"secid": secid, "error": str(exc)},
                )
        return self._make_synthetic_bundle(secid, slice_df)

    @staticmethod
    def _check_exit(
        pos: OpenPosition,
        close: float,
        bars_held: int,
        params: ExitParams,
    ) -> Tuple[str, float]:
        entry = pos.trade.entry_price
        ret_pct = (close - entry) / entry * 100.0
        pos.peak_ret_pct = max(pos.peak_ret_pct, ret_pct)

        eff_sl = params.stop_loss_pct
        if params.breakeven_after_pct > 0 and pos.peak_ret_pct >= params.breakeven_after_pct:
            eff_sl = min(eff_sl, 0.05)

        if (
            params.trailing_stop_pct > 0
            and params.trail_arm_after_pct > 0
            and pos.peak_ret_pct >= params.trail_arm_after_pct
        ):
            trail_floor = pos.peak_ret_pct - params.trailing_stop_pct
            if ret_pct <= trail_floor:
                return "trailing_stop", ret_pct

        if ret_pct >= params.take_profit_pct:
            return "take_profit", ret_pct
        if ret_pct <= -eff_sl:
            return "stop_loss", ret_pct
        if bars_held >= params.max_bars_hold:
            return "max_hold", ret_pct
        return "", ret_pct

    @staticmethod
    def _close_trade(
        trade: Trade,
        exit_ts: datetime,
        close: float,
        ret_pct: float,
        bars_held: int,
        reason: str,
        order_cash_rub: float,
    ) -> None:
        trade.exit_time = exit_ts
        trade.exit_price = close
        trade.pnl_pct = ret_pct
        gross = order_cash_rub * ret_pct / 100.0
        exit_value = order_cash_rub * (1.0 + ret_pct / 100.0)
        commission_side = float(
            getattr(get_settings(), "bt_commission_pct_per_side", 0.0005)
        )
        slippage = float(getattr(get_settings(), "bt_slippage_pct", 0.0005))
        commission_total = (order_cash_rub + exit_value) * commission_side
        slippage_cost = (order_cash_rub + exit_value) * slippage
        net = gross - commission_total - slippage_cost
        trade.gross_pnl_rub = gross
        trade.commission_total_rub = commission_total + slippage_cost
        trade.net_pnl_rub = net
        trade.pnl_rub = net
        trade.bars_held = bars_held
        trade.exit_reason = reason

    @staticmethod
    def _in_session(
        ts: datetime,
        session_start: time,
        session_end: time,
        weekdays: tuple[int, ...],
    ) -> bool:
        local = ts.astimezone(MSK)
        if local.weekday() not in weekdays:
            return False
        now_t = local.time()
        return session_start <= now_t <= session_end

    def _make_synthetic_bundle(self, secid: str, candles_slice: pd.DataFrame) -> FeatureBundle:
        """Candles-only features when ALGOPACK rows are absent."""
        bar_ts = _bar_ts(candles_slice["begin"].iloc[-1])
        bundle = FeatureBundle(
            secid=secid,
            ts=bar_ts,
            features={},
            data_quality={
                "source": "backtest_candles",
                "quality_score": 0.45,
                "freshness_ok": True,
            },
        )
        try:
            close = candles_slice["close"].astype(float)
            open_ = (
                candles_slice["open"].astype(float)
                if "open" in candles_slice.columns
                else close
            )
            vol = (
                candles_slice["volume"].astype(float)
                if "volume" in candles_slice.columns
                else pd.Series([0.0] * len(close))
            )
            last = float(close.iloc[-1])
            bundle.last_price = last
            feats: Dict[str, Any] = {"last_close": last, "last_price": last}

            def _ret(lag: int) -> Optional[float]:
                if len(close) <= lag:
                    return None
                base = float(close.iloc[-1 - lag])
                if base == 0:
                    return None
                return float((last - base) / base)

            for key, lag in (
                ("return_1_bar", 1),
                ("return_3_bar", 3),
                ("return_6_bar", 6),
                ("return_12_bar", 12),
            ):
                r = _ret(lag)
                if r is not None:
                    feats[key] = r

            ema9 = close.ewm(span=9, adjust=False).mean()
            ema21 = close.ewm(span=21, adjust=False).mean()
            feats["ema_9_above_21"] = bool(ema9.iloc[-1] > ema21.iloc[-1])
            feats["close_above_ema21"] = bool(last > ema21.iloc[-1])
            feats["close_above_ema9"] = bool(last > ema9.iloc[-1])

            delta = close.diff()
            gain = delta.clip(lower=0).rolling(14).mean()
            loss = (-delta.clip(upper=0)).rolling(14).mean()
            rs = gain.iloc[-1] / loss.iloc[-1] if loss.iloc[-1] else 0
            feats["rsi14"] = float(100 - (100 / (1 + rs))) if loss.iloc[-1] else 50.0

            vwap = (close * vol).sum() / vol.sum() if vol.sum() > 0 else last
            feats["distance_to_vwap_pct"] = float((last / vwap - 1) * 100) if vwap else 0.0

            if len(vol) >= 20:
                mu = vol.tail(20).mean()
                sd = vol.tail(20).std() or 1.0
                feats["volume_zscore"] = float((vol.iloc[-1] - mu) / sd)
                bar_value = close * vol
                v_mu = bar_value.tail(20).mean()
                v_sd = bar_value.tail(20).std() or 1.0
                feats["value_zscore"] = float((bar_value.iloc[-1] - v_mu) / v_sd)

            win = min(12, len(close))
            tail_c = close.tail(win)
            tail_o = open_.tail(win)
            tail_v = vol.tail(win)
            up_mask = tail_c >= tail_o
            up_vol = float(tail_v[up_mask].sum())
            dn_vol = float(tail_v[~up_mask].sum())
            tot_vol = up_vol + dn_vol
            if tot_vol > 0:
                feats["buy_volume_ratio"] = up_vol / tot_vol
                signed = tail_v.where(up_mask, -tail_v)
                feats["disb_now"] = float(signed.sum() / tot_vol)
            else:
                feats["buy_volume_ratio"] = 0.5
                feats["disb_now"] = 0.0

            r3 = feats.get("return_3_bar")
            r6 = feats.get("return_6_bar")
            if r3 is not None and r6 is not None:
                feats["aggressive_buy_pressure"] = float((r3 + r6) / 2.0)
            elif r3 is not None:
                feats["aggressive_buy_pressure"] = float(r3)

            imb = float(feats.get("disb_now") or 0.0)
            feats["imbalance_bbo"] = imb
            feats["imbalance_val"] = imb * 0.85
            feats["spread_bbo"] = last * 0.0008
            feats["spread_1mio"] = last * 0.002
            feats["liquidity_score"] = 0.55
            feats["slippage_1mio_bps"] = 18.0
            feats["realized_vol"] = float(close.pct_change().tail(20).std() or 0.01)
            bundle.features = feats
        except Exception as exc:
            _LOG.warning("synthetic_bundle_failed", extra={"secid": secid, "error": str(exc)})
        return bundle

    @staticmethod
    def _summarize(
        trades: List[Trade],
        exposure_bars: int,
        total_bars: int,
        *,
        initial_capital_rub: float,
        final_cash: float,
        date_from: date,
        date_till: date,
        buy_score_threshold: float,
        min_confidence_buy: float,
        regime_days: Dict[date, DayRegime],
        policy: Optional[BacktestPolicy] = None,
    ) -> BacktestResult:
        if not trades:
            return BacktestResult(
                trades=[],
                summary={
                    "trades": 0,
                    "period": f"{date_from} .. {date_till}",
                    "note": "no trades triggered",
                },
            )

        returns = np.array([t.pnl_pct / 100.0 for t in trades if t.pnl_pct is not None])
        equity_curve = (1.0 + returns).cumprod()
        total_return = float(equity_curve[-1] - 1.0) if len(returns) else 0.0
        running_max = np.maximum.accumulate(equity_curve) if len(returns) else np.array([1.0])
        drawdowns = (running_max - equity_curve) / running_max if len(returns) else np.array([0.0])
        max_dd = float(drawdowns.max()) if len(drawdowns) else 0.0
        winrate = float(np.mean(returns > 0)) if len(returns) else 0.0
        avg_return = float(np.mean(returns)) if len(returns) else 0.0
        exposure = exposure_bars / total_bars if total_bars else 0.0

        by_week: Dict[str, List[float]] = {}
        by_exit: Dict[str, int] = {}
        for t in trades:
            if t.entry_time and t.pnl_pct is not None:
                by_week.setdefault(t.entry_time.strftime("%Y-W%W"), []).append(t.pnl_pct)
            by_exit[t.exit_reason] = by_exit.get(t.exit_reason, 0) + 1

        weekly = {
            wk: {
                "trades": len(pnls),
                "sum_pnl_pct": round(sum(pnls), 2),
                "winrate_pct": round(100.0 * sum(1 for p in pnls if p > 0) / len(pnls), 1),
            }
            for wk, pnls in sorted(by_week.items())
        }

        by_ticker: Dict[str, int] = {}
        for t in trades:
            by_ticker[t.secid] = by_ticker.get(t.secid, 0) + 1

        regime_summary = {
            d.isoformat(): r.label for d, r in sorted(regime_days.items())
        }

        return BacktestResult(
            trades=trades,
            total_return=total_return,
            max_drawdown=max_dd,
            winrate=winrate,
            avg_trade_return=avg_return,
            exposure=float(exposure),
            summary={
                "period": f"{date_from} .. {date_till}",
                "trades": len(trades),
                "total_return_pct": round(total_return * 100.0, 2),
                "portfolio_return_pct": round(
                    (final_cash - initial_capital_rub) / initial_capital_rub * 100.0, 2
                ),
                "max_drawdown_pct": round(max_dd * 100.0, 2),
                "winrate_pct": round(winrate * 100.0, 1),
                "avg_trade_return_pct": round(avg_return * 100.0, 3),
                "exposure_pct": round(exposure * 100.0, 1),
                "weekly": weekly,
                "trades_by_ticker": by_ticker,
                "exit_reasons": by_exit,
                "regime_by_day": regime_summary,
                "buy_score_threshold": buy_score_threshold,
                "min_confidence_buy": min_confidence_buy,
                "policy": {
                    "entry_window": (
                        f"{policy.portfolio.entry_window_start}-"
                        f"{policy.portfolio.entry_window_end}"
                        if policy
                        else ""
                    ),
                    "max_new_entries_per_day": (
                        policy.portfolio.max_new_entries_per_day if policy else 0
                    ),
                    "regime_enabled": policy.regime.enabled if policy else False,
                    "use_algopack_features": (
                        policy.use_algopack_features if policy else False
                    ),
                },
            },
        )


def parse_date(text: str) -> date:
    return datetime.strptime(text, "%Y-%m-%d").date()
