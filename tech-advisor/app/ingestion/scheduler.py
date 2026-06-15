"""Polling orchestrator for the technical advisor.

Cadences (per spec):

* ``marketdata`` / ``alerts`` -> every ``POLL_INTERVAL_SECONDS`` (~60s)
* ALGOPACK ``tradestats``/``orderstats``/``obstats`` -> every
  ``SUPER_CANDLE_INTERVAL_SECONDS`` (~300s) with a 10-20s lag
* ``hi2`` -> once a day after ``HI2_HOUR_MSK:HI2_MINUTE_MSK`` MSK
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

from app.calendar.trading_calendar import TradingCalendarService
from app.clients.moex_client import MoexClient
from app.config import Settings, get_settings
from app.ingestion.backfill import Backfiller
from app.ingestion.candle_preflight import intervals_needing_refresh, tradestats_needing_refresh
from app.ingestion.normalizers import (
    normalize_alerts,
    normalize_candles,
    normalize_hi2,
    normalize_marketdata,
    normalize_obstats,
    normalize_orderstats,
    normalize_tradestats,
)
from app.ingestion.snapshot_helpers import normalize_orderbook_snapshot, normalize_trade_tape
from app.debug_trace import debug_log
from app.logging_config import get_logger
from app.storage.repository import Repository
from app.utils.time import is_msk_trading_window, msk_today, now_msk

_LOG = get_logger(__name__)


@dataclass
class CycleResult:
    fetched: Dict[str, int] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)


class IngestionService:
    """High-level ingestion façade used by CLI ``once`` and ``run``."""

    def __init__(
        self,
        repo: Repository,
        client: MoexClient,
        settings: Optional[Settings] = None,
    ) -> None:
        self.repo = repo
        self.client = client
        self.settings = settings or get_settings()
        self.calendar = TradingCalendarService(repo, client, self.settings)
        self._last_super = 0.0
        self._last_market = 0.0
        self._last_hi2_date: Optional[date] = None
        self._stop = threading.Event()

    # ------------------------------------------------------------------
    # Sub-cycles
    # ------------------------------------------------------------------
    def fetch_super_candles(self) -> Dict[str, int]:
        """Fetch latest tradestats / orderstats / obstats for today."""
        out: Dict[str, int] = {"tradestats": 0, "orderstats": 0, "obstats": 0}
        if not self.client.has_token:
            return out
        today = msk_today()
        try:
            rows = self.client.fetch_tradestats(date_from=today, latest=True)
            out["tradestats"] = self.repo.save_tradestats(normalize_tradestats(rows))
        except Exception as exc:
            _LOG.warning("fetch_tradestats_failed", extra={"error": str(exc)})
        try:
            rows = self.client.fetch_orderstats(date_from=today, latest=True)
            out["orderstats"] = self.repo.save_orderstats(normalize_orderstats(rows))
        except Exception as exc:
            _LOG.warning("fetch_orderstats_failed", extra={"error": str(exc)})
        try:
            rows = self.client.fetch_obstats(date_from=today, latest=True)
            out["obstats"] = self.repo.save_obstats(normalize_obstats(rows))
        except Exception as exc:
            _LOG.warning("fetch_obstats_failed", extra={"error": str(exc)})
        return out

    def fetch_alerts(self) -> int:
        if not self.client.has_token:
            return 0
        try:
            rows = self.client.fetch_alerts(date_from=msk_today())
            return self.repo.save_alerts(normalize_alerts(rows))
        except Exception as exc:
            _LOG.warning("fetch_alerts_failed", extra={"error": str(exc)})
            return 0

    def fetch_marketdata(self) -> int:
        universe = self.settings.universe
        try:
            md = self.client.fetch_marketdata(secids=universe)
        except Exception as exc:
            _LOG.warning("fetch_marketdata_failed", extra={"error": str(exc)})
            return 0
        rows = list(md.values())
        return self.repo.save_marketdata_snapshot(normalize_marketdata(rows))

    def fetch_intraday_candles(
        self,
        trading_days: Optional[int] = None,
        intervals: Optional[List[int]] = None,
        tickers: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        out: Dict[str, int] = {}
        days = trading_days or self.settings.candle_backfill_trading_days
        self.calendar.ensure_synced()
        start = self.calendar.backfill_start_date(days)
        till = msk_today()
        use_intervals = intervals or self.settings.candle_intervals
        universe = list(tickers or self.settings.universe)
        total_u = len(universe)
        completed: List[str] = []
        _LOG.info(
            "fetch_candles_start total=%s days=%s tickers=%s",
            total_u,
            days,
            ",".join(universe),
        )
        for idx, secid in enumerate(universe):
            pending = universe[idx + 1 :]
            total = 0
            for interval_min in use_intervals:
                try:
                    if interval_min == 1:
                        max_pages = 30
                    elif interval_min in (60, 24):
                        max_pages = 50
                    else:
                        max_pages = 20
                    rows = self.client.fetch_candles(
                        secid=secid,
                        date_from=start,
                        date_till=till,
                        interval=interval_min,
                        max_pages=max_pages,
                    )
                    saved = self.repo.save_intraday_candles(
                        normalize_candles(rows, secid, interval_min=interval_min)
                    )
                    total += saved
                    _LOG.info(
                        "fetch_candles_ok secid=%s interval=%sm bars=%s",
                        secid,
                        interval_min,
                        saved,
                    )
                except Exception as exc:
                    _LOG.warning(
                        "fetch_candles_failed secid=%s interval=%sm error=%s",
                        secid,
                        interval_min,
                        exc,
                        extra={"secid": secid, "interval": interval_min, "error": str(exc)},
                    )
            out[secid] = total
            completed.append(secid)
            Backfiller._log_ticker_progress(
                secid,
                completed,
                total_u,
                pending,
                {"candles": total},
            )
        return out

    def fetch_orderbook_snapshots(self) -> int:
        if not self.settings.enable_orderbook_snapshot:
            return 0
        saved = 0
        for secid in self.settings.universe:
            try:
                raw = self.client.fetch_orderbook(secid)
                self.repo.save_orderbook_snapshot(normalize_orderbook_snapshot(secid, raw))
                saved += 1
            except Exception as exc:
                _LOG.warning("fetch_orderbook_failed", extra={"secid": secid, "error": str(exc)})
        return saved

    def fetch_trades_tape(self) -> int:
        if not self.settings.enable_trades_tape:
            return 0
        saved = 0
        for secid in self.settings.universe:
            try:
                rows = self.client.fetch_trades(secid, limit=100)
                self.repo.save_trade_tape_snapshot(normalize_trade_tape(secid, rows))
                saved += 1
            except Exception as exc:
                _LOG.warning("fetch_trades_failed", extra={"secid": secid, "error": str(exc)})
        return saved

    def sync_calendar(self) -> int:
        return self.calendar.sync()

    def fetch_hi2(self) -> int:
        if not self.client.has_token:
            return 0
        try:
            rows = self.client.fetch_hi2(date_from=msk_today(), date_till=msk_today())
            return self.repo.save_hi2(normalize_hi2(rows))
        except Exception as exc:
            _LOG.warning("fetch_hi2_failed", extra={"error": str(exc)})
            return 0

    # ------------------------------------------------------------------
    # One cycle
    # ------------------------------------------------------------------
    def run_once(self, refresh_candles: bool = True) -> CycleResult:
        start = time.time()
        result = CycleResult()
        try:
            self.calendar.sync()
        except Exception as exc:
            result.errors.append(f"calendar: {exc}")

        try:
            result.fetched["marketdata"] = self.fetch_marketdata()
        except Exception as exc:
            result.errors.append(f"marketdata: {exc}")

        try:
            result.fetched["alerts"] = self.fetch_alerts()
        except Exception as exc:
            result.errors.append(f"alerts: {exc}")

        try:
            sc = self.fetch_super_candles()
            for k, v in sc.items():
                result.fetched[k] = v
            if self.settings.enable_giga_daily and any(sc.values()):
                from app.features.giga_daily import GigaDailyAggregator

                aggregator = GigaDailyAggregator(self.repo)
                counts = aggregator.compute_universe(
                    self.settings.universe,
                    tradedate=msk_today().isoformat(),
                )
                result.fetched["giga_daily"] = sum(counts.values())
                from app.features.giga_momentum import compute_giga_momentum_ranks

                ranks = compute_giga_momentum_ranks(
                    self.repo,
                    self.settings.universe,
                    tradedate=msk_today().isoformat(),
                )
                result.fetched["giga_momentum"] = self.repo.save_giga_momentum_ranks(
                    msk_today().isoformat(), ranks
                )
        except Exception as exc:
            result.errors.append(f"super_candles: {exc}")

        if refresh_candles:
            try:
                candles = self.fetch_intraday_candles()
                result.fetched["candles"] = sum(candles.values())
            except Exception as exc:
                result.errors.append(f"candles: {exc}")

        try:
            result.fetched["orderbook_snapshots"] = self.fetch_orderbook_snapshots()
        except Exception as exc:
            result.errors.append(f"orderbook: {exc}")
        try:
            result.fetched["trade_tape"] = self.fetch_trades_tape()
        except Exception as exc:
            result.errors.append(f"trades: {exc}")

        # HI2 once a day after the configured threshold.
        today = msk_today()
        if self._last_hi2_date != today:
            now = now_msk()
            if (now.hour, now.minute) >= (self.settings.hi2_hour_msk, self.settings.hi2_minute_msk):
                try:
                    result.fetched["hi2"] = self.fetch_hi2()
                    self._last_hi2_date = today
                except Exception as exc:
                    result.errors.append(f"hi2: {exc}")

        elapsed = time.time() - start
        self.repo.log_event(
            level="INFO" if not result.errors else "WARNING",
            event_type="ingestion_cycle",
            message=f"cycle done in {elapsed:.2f}s",
            payload={"fetched": result.fetched, "errors": result.errors, "elapsed_s": round(elapsed, 3)},
        )
        return result

    # ------------------------------------------------------------------
    def lightweight_backfill_if_empty(self, days: int = 5) -> None:
        """Run a backfill only if the DB looks empty for the universe."""
        ages = self.repo.last_ingestion_age()
        # #region agent log
        debug_log(
            "scheduler.py:lightweight_backfill_if_empty",
            "ages_check",
            {"ages": ages, "days": days, "trigger": all((v is None or v > 7 * 24 * 3600) for v in ages.values())},
            hypothesis_id="D",
        )
        # #endregion
        if all((v is None or v > 7 * 24 * 3600) for v in ages.values()):
            _LOG.info("lightweight_backfill_triggered", extra={"days": days})
            backfiller = Backfiller(self.repo, self.client, self.settings)
            backfiller.backfill_universe(self.settings.universe, days=days)
            # #region agent log
            debug_log(
                "scheduler.py:lightweight_backfill_if_empty",
                "lightweight_backfill_done",
                {"days": days, "universe_size": len(self.settings.universe)},
                hypothesis_id="D",
            )
            # #endregion

    def ensure_universe_lookback(self) -> None:
        """Backfill recent ALGOPACK history for universe tickers when bars are sparse.

        Poll ingestion only appends ``latest`` super-candles; after a restart feature
        windows (z-score, rolling means) need roughly a full session of 5m bars.
        """
        days = int(self.settings.universe_lookback_days)
        if days <= 0:
            return
        if not self.client.has_token:
            _LOG.info("universe_lookback_skipped", extra={"reason": "no_moex_token"})
            return

        hours = max(1, int(self.settings.universe_lookback_hours))
        min_bars = max(1, int(self.settings.universe_lookback_min_bars))
        since = now_msk() - timedelta(hours=hours)
        if since.tzinfo is not None:
            since = since.replace(tzinfo=None)

        universe = self.settings.universe
        needs: List[str] = []
        bar_counts: Dict[str, int] = {}
        for secid in universe:
            n = self.repo.count_tradestats_since(secid, since)
            bar_counts[secid] = n
            if n < min_bars:
                needs.append(secid)
        # #region agent log
        debug_log(
            "scheduler.py:ensure_universe_lookback",
            "bar_counts",
            {"needs": needs, "min_bars": min_bars, "hours": hours, "days": days, "sample": dict(list(bar_counts.items())[:3])},
            hypothesis_id="A",
        )
        # #endregion

        if not needs:
            _LOG.info(
                "universe_lookback_skipped",
                extra={"reason": "sufficient_bars", "hours": hours, "min_bars": min_bars},
            )
            return

        _LOG.info(
            "universe_lookback_started",
            extra={"days": days, "hours": hours, "min_bars": min_bars, "tickers": needs},
        )
        backfiller = Backfiller(self.repo, self.client, self.settings)
        counts = backfiller.backfill_tickers(needs, days=days)
        # #region agent log
        debug_log(
            "scheduler.py:ensure_universe_lookback",
            "lookback_done",
            {"tickers": needs, "counts": counts},
            hypothesis_id="A",
        )
        # #endregion
        self.repo.log_event(
            level="INFO",
            event_type="universe_lookback_done",
            message=f"universe lookback days={days} tickers={len(needs)}",
            payload={"days": days, "hours": hours, "min_bars": min_bars, "tickers": needs, "counts": counts},
        )

    def ensure_candle_history_backfill(self) -> None:
        """Backfill ISS candles when DB history is below agent bar targets (legacy hook)."""
        from app.ingestion.candle_preflight import assess_coverage, intervals_for_timeframes

        days = int(self.settings.candle_backfill_trading_days)
        if days <= 0:
            return

        report = assess_coverage(self.repo, self.settings)
        if report.ok:
            _LOG.info(
                "candle_history_backfill_skipped",
                extra={"reason": "sufficient_bars"},
            )
            return

        self.calendar.ensure_synced()
        _LOG.info(
            "candle_history_backfill_started",
            extra={"days": days, "tickers": report.sparse_tickers},
        )
        backfiller = Backfiller(self.repo, self.client, self.settings, self.calendar)
        start, till = backfiller._date_range(days)
        result: dict[str, dict[str, int]] = {}
        for secid in report.sparse_tickers:
            tf_short = report.shortfalls.get(secid, {})
            need_intervals = intervals_for_timeframes(set(tf_short.keys()))
            if not need_intervals:
                continue
            interval_counts = backfiller.backfill_candle_intervals(
                secid, start, till, need_intervals
            )
            result[secid] = {str(k): v for k, v in interval_counts.items()}
        self.repo.log_event(
            level="INFO",
            event_type="candle_history_backfill_done",
            message=f"candle backfill days={days} tickers={len(report.sparse_tickers)}",
            payload={"days": days, "tickers": report.sparse_tickers, "result": result},
        )

    def refresh_sparse_tradestats(self) -> Dict[str, int]:
        """Backfill 5m tradestats only for tickers below coverage threshold."""
        if not self.client.has_token:
            return {}
        sparse = tradestats_needing_refresh(self.repo, self.settings)
        if not sparse:
            return {}
        days = max(1, int(self.settings.universe_lookback_days or 2))
        backfiller = Backfiller(self.repo, self.client, self.settings, self.calendar)
        out: Dict[str, int] = {}
        for secid in sparse:
            counts = backfiller.backfill_ticker(secid, days=days)
            out[secid] = int(counts.get("tradestats", 0))
        return out

    def _fast_candle_intervals(self) -> List[int]:
        """1m ISS candles refreshed every poll (5m comes from tradestats/super cycle)."""
        if 1 in self.settings.candle_intervals:
            return [1]
        return []

    def _slow_candle_intervals(self) -> List[int]:
        """10m/1h/1d ISS candles — only when below coverage threshold."""
        return intervals_needing_refresh(self.repo, self.settings)

    def apply_candle_retention(self) -> Dict[str, int]:
        """Time-based retention for slow candles + size-based trim for 1m/5m."""
        removed = self.repo.apply_retention(
            trading_days=self.settings.raw_cache_retention_trading_days,
            candle_trading_days=self.settings.candle_retention_trading_days,
        )
        size_removed = self.repo.apply_fast_data_size_retention(
            self.settings.candle_db_max_bytes
        )
        removed.update({f"size_{k}": v for k, v in size_removed.items() if v})
        return removed

    # ------------------------------------------------------------------
    # Long-running loop
    # ------------------------------------------------------------------
    def stop(self) -> None:
        self._stop.set()

    def run_forever(self, on_cycle: Optional[Callable[[CycleResult], None]] = None) -> None:
        poll = max(5, self.settings.poll_interval_seconds)
        super_poll = max(poll, self.settings.super_candle_interval_seconds)
        next_super = 0.0
        next_candles = 0.0
        next_retention = 0.0
        retention_period = 6 * 3600  # 6h
        _LOG.info(
            "scheduler_started",
            extra={
                "poll_interval": poll,
                "super_interval": super_poll,
                "universe_size": len(self.settings.universe),
            },
        )
        while not self._stop.is_set():
            cycle_start = time.time()
            result = CycleResult()
            try:
                result.fetched["marketdata"] = self.fetch_marketdata()
            except Exception as exc:
                result.errors.append(f"marketdata: {exc}")
            try:
                result.fetched["alerts"] = self.fetch_alerts()
            except Exception as exc:
                result.errors.append(f"alerts: {exc}")

            now = time.time()
            if now >= next_super:
                # Spec says: 5min + small lag 10-20s.
                if is_msk_trading_window():
                    time.sleep(15)
                try:
                    sc = self.fetch_super_candles()
                    for k, v in sc.items():
                        result.fetched[k] = v
                except Exception as exc:
                    result.errors.append(f"super_candles: {exc}")
                next_super = now + super_poll

            if now >= next_candles:
                try:
                    fast = self._fast_candle_intervals()
                    if fast:
                        candles = self.fetch_intraday_candles(intervals=fast)
                        result.fetched["candles_1m"] = sum(candles.values())
                    slow = self._slow_candle_intervals()
                    if slow:
                        slow_candles = self.fetch_intraday_candles(intervals=slow)
                        result.fetched["candles_slow"] = sum(slow_candles.values())
                    sparse_5m = tradestats_needing_refresh(self.repo, self.settings)
                    if sparse_5m:
                        ts_counts = self.refresh_sparse_tradestats()
                        result.fetched["tradestats_sparse"] = sum(ts_counts.values())
                except Exception as exc:
                    result.errors.append(f"candles: {exc}")
                next_candles = now + super_poll

            try:
                result.fetched["orderbook_snapshots"] = self.fetch_orderbook_snapshots()
            except Exception as exc:
                result.errors.append(f"orderbook: {exc}")
            try:
                result.fetched["trade_tape"] = self.fetch_trades_tape()
            except Exception as exc:
                result.errors.append(f"trades: {exc}")

            today = msk_today()
            if self._last_hi2_date != today:
                msk = now_msk()
                if (msk.hour, msk.minute) >= (self.settings.hi2_hour_msk, self.settings.hi2_minute_msk):
                    try:
                        result.fetched["hi2"] = self.fetch_hi2()
                        self._last_hi2_date = today
                    except Exception as exc:
                        result.errors.append(f"hi2: {exc}")

            if now >= next_retention:
                try:
                    removed = self.apply_candle_retention()
                    # #region agent log
                    debug_log(
                        "scheduler.py:run_forever",
                        "retention_applied",
                        {
                            "removed": removed,
                            "raw_trading_days": self.settings.raw_cache_retention_trading_days,
                            "candle_trading_days": self.settings.candle_retention_trading_days,
                        },
                        hypothesis_id="G",
                        run_id="post-fix",
                    )
                    # #endregion
                    self.repo.log_event(
                        level="INFO",
                        event_type="retention_applied",
                        message="raw cache retention applied",
                        payload={
                            "removed": removed,
                            "trading_days": self.settings.raw_cache_retention_trading_days,
                        },
                    )
                except Exception as exc:
                    result.errors.append(f"retention: {exc}")
                next_retention = now + retention_period

            elapsed = time.time() - cycle_start
            self.repo.log_event(
                level="INFO" if not result.errors else "WARNING",
                event_type="ingestion_cycle",
                message=f"cycle done in {elapsed:.2f}s",
                payload={"fetched": result.fetched, "errors": result.errors, "elapsed_s": round(elapsed, 3)},
            )
            # #region agent log
            debug_log(
                "scheduler.py:run_forever",
                "ingestion_cycle_done",
                {"elapsed_s": round(elapsed, 3), "fetched": result.fetched, "errors": result.errors},
                hypothesis_id="C",
            )
            # #endregion
            if on_cycle is not None:
                cb_start = time.time()
                try:
                    on_cycle(result)
                except Exception as exc:
                    _LOG.error("on_cycle_callback_failed", extra={"error": str(exc)})
                    # #region agent log
                    debug_log(
                        "scheduler.py:run_forever",
                        "on_cycle_failed",
                        {"error": str(exc), "elapsed_s": round(time.time() - cb_start, 3)},
                        hypothesis_id="B",
                    )
                    # #endregion
                else:
                    # #region agent log
                    debug_log(
                        "scheduler.py:run_forever",
                        "on_cycle_done",
                        {"elapsed_s": round(time.time() - cb_start, 3)},
                        hypothesis_id="B",
                    )
                    # #endregion

            # Sleep until next poll, but exit promptly on stop.
            sleep_for = max(1.0, poll - (time.time() - cycle_start))
            self._stop.wait(timeout=sleep_for)
