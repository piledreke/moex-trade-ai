"""Historical backfill of ALGOPACK datasets + multi-interval candles."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional

from app.calendar.trading_calendar import TradingCalendarService
from app.clients.moex_client import MoexClient
from app.config import Settings, get_settings
from app.ingestion.normalizers import (
    normalize_alerts,
    normalize_candles,
    normalize_hi2,
    normalize_obstats,
    normalize_orderstats,
    normalize_tradestats,
)
from app.logging_config import get_logger
from app.storage.repository import Repository
from app.utils.time import msk_today

_LOG = get_logger(__name__)


class Backfiller:
    """Pull last N trading days of historic data into local SQLite."""

    def __init__(
        self,
        repo: Repository,
        client: MoexClient,
        settings: Optional[Settings] = None,
        calendar: Optional[TradingCalendarService] = None,
    ) -> None:
        self.repo = repo
        self.client = client
        self.settings = settings or get_settings()
        self.calendar = calendar or TradingCalendarService(repo, client, self.settings)

    def _date_range(self, trading_days: int) -> tuple[date, date]:
        self.calendar.ensure_synced()
        till = msk_today()
        start = self.calendar.backfill_start_date(trading_days, ref=till)
        return start, till

    @staticmethod
    def _log_ticker_progress(
        secid: str,
        completed: List[str],
        total: int,
        pending: List[str],
        counts: Dict[str, Any],
    ) -> None:
        done_n = len(completed)
        candles = counts.get("candles", 0)
        if isinstance(candles, dict):
            candle_summary = ",".join(f"{k}m:{v}" for k, v in sorted(candles.items()))
        else:
            candle_summary = str(candles)
        pending_preview = ",".join(pending[:6])
        if len(pending) > 6:
            pending_preview += ",…"
        _LOG.info(
            "backfill_progress %d/%d | готово: %s | свечи %s: %s | осталось: %s",
            done_n,
            total,
            ", ".join(completed) if completed else "—",
            secid,
            candle_summary or "0",
            pending_preview or "—",
            extra={
                "secid": secid,
                "done": done_n,
                "total": total,
                "completed_tickers": completed,
                "pending_tickers": pending,
                "counts": counts,
            },
        )

    def _backfill_candles(self, secid: str, start: date, till: date) -> int:
        total = 0
        for interval in self.settings.candle_intervals:
            max_pages = 80 if interval == 1 else 50
            try:
                rows = self.client.fetch_candles(
                    secid=secid,
                    date_from=start,
                    date_till=till,
                    interval=interval,
                    max_pages=max_pages,
                )
                saved = self.repo.save_intraday_candles(
                    normalize_candles(rows, secid, interval_min=interval)
                )
                total += saved
                _LOG.info(
                    "backfill_candles_ok secid=%s interval=%sm bars=%s",
                    secid,
                    interval,
                    saved,
                )
            except Exception as exc:
                _LOG.warning(
                    "backfill_candles_failed secid=%s interval=%sm error=%s",
                    secid,
                    interval,
                    exc,
                    extra={"secid": secid, "interval": interval, "error": str(exc)},
                )
        return total

    def backfill_candle_intervals(
        self,
        secid: str,
        start: date,
        till: date,
        intervals: Iterable[int],
    ) -> Dict[int, int]:
        """Fetch and persist only the requested candle intervals."""
        counts: Dict[int, int] = {}
        for interval in intervals:
            max_pages = 80 if interval == 1 else 50
            try:
                rows = self.client.fetch_candles(
                    secid=secid,
                    date_from=start,
                    date_till=till,
                    interval=interval,
                    max_pages=max_pages,
                )
                saved = self.repo.save_intraday_candles(
                    normalize_candles(rows, secid, interval_min=interval)
                )
                counts[int(interval)] = saved
                _LOG.info(
                    "backfill_candles_ok secid=%s interval=%sm bars=%s",
                    secid,
                    interval,
                    saved,
                )
            except Exception as exc:
                _LOG.warning(
                    "backfill_candles_failed secid=%s interval=%sm error=%s",
                    secid,
                    interval,
                    exc,
                    extra={"secid": secid, "interval": interval, "error": str(exc)},
                )
                counts[int(interval)] = 0
        return counts

    # ------------------------------------------------------------------
    def backfill_ticker(self, secid: str, days: int) -> Dict[str, int]:
        """Backfill ALGOPACK datasets + configured candle intervals for one ticker."""
        trading_days = max(1, int(days))
        start, till = self._date_range(trading_days)
        counts: Dict[str, int] = {}

        if self.client.has_token:
            try:
                rows = self.client.fetch_tradestats(secid=secid, date_from=start, date_till=till)
                counts["tradestats"] = self.repo.save_tradestats(normalize_tradestats(rows))
            except Exception as exc:
                _LOG.warning("backfill_tradestats_failed", extra={"secid": secid, "error": str(exc)})
                counts["tradestats"] = 0
            try:
                rows = self.client.fetch_orderstats(secid=secid, date_from=start, date_till=till)
                counts["orderstats"] = self.repo.save_orderstats(normalize_orderstats(rows))
            except Exception as exc:
                _LOG.warning("backfill_orderstats_failed", extra={"secid": secid, "error": str(exc)})
                counts["orderstats"] = 0
            try:
                rows = self.client.fetch_obstats(secid=secid, date_from=start, date_till=till)
                counts["obstats"] = self.repo.save_obstats(normalize_obstats(rows))
            except Exception as exc:
                _LOG.warning("backfill_obstats_failed", extra={"secid": secid, "error": str(exc)})
                counts["obstats"] = 0
            try:
                rows = self.client.fetch_alerts(secid=secid, date_from=start, date_till=till)
                counts["alerts"] = self.repo.save_alerts(normalize_alerts(rows))
            except Exception as exc:
                _LOG.warning("backfill_alerts_failed", extra={"secid": secid, "error": str(exc)})
                counts["alerts"] = 0
            try:
                rows = self.client.fetch_hi2(secid=secid, date_from=start, date_till=till)
                counts["hi2"] = self.repo.save_hi2(normalize_hi2(rows))
            except Exception as exc:
                _LOG.warning("backfill_hi2_failed", extra={"secid": secid, "error": str(exc)})
                counts["hi2"] = 0
        else:
            counts.update({"tradestats": 0, "orderstats": 0, "obstats": 0, "alerts": 0, "hi2": 0})

        counts["candles"] = self._backfill_candles(secid, start, till)
        _LOG.info(
            "backfill_ticker_done",
            extra={"secid": secid, "trading_days": trading_days, "from": str(start), **counts},
        )
        return counts

    def backfill_tickers(self, tickers: Iterable[str], days: int) -> Dict[str, Dict[str, int]]:
        tickers_list = list(tickers)
        total = len(tickers_list)
        out: Dict[str, Dict[str, int]] = {}
        completed: List[str] = []
        _LOG.info(
            "backfill_universe_start total=%s days=%s tickers=%s",
            total,
            days,
            ",".join(tickers_list),
        )
        for idx, secid in enumerate(tickers_list):
            pending = tickers_list[idx + 1 :]
            out[secid] = self.backfill_ticker(secid, days)
            completed.append(secid)
            self._log_ticker_progress(secid, completed, total, pending, out[secid])
        return out

    def backfill_universe(self, universe: Iterable[str], days: int) -> Dict[str, Dict[str, int]]:
        self.calendar.sync()
        universe_list = list(universe)
        _LOG.info(
            "backfill_universe_start days=%s tickers=%s",
            days,
            ",".join(universe_list),
        )
        out = self.backfill_tickers(universe_list, days)
        self.repo.log_event(
            level="INFO",
            event_type="backfill_universe_done",
            message=f"backfill universe={len(out)} trading_days={days}",
            payload={"trading_days": days, "tickers": list(out.keys())},
        )
        return out

    def backfill_ticker_range(
        self,
        secid: str,
        date_from: date,
        date_till: date,
    ) -> Dict[str, int]:
        """Backfill ALGOPACK + all candle intervals for an explicit calendar range."""
        counts: Dict[str, int] = {}

        if self.client.has_token:
            for name, fetcher, saver, normalizer in (
                ("tradestats", self.client.fetch_tradestats, self.repo.save_tradestats, normalize_tradestats),
                ("orderstats", self.client.fetch_orderstats, self.repo.save_orderstats, normalize_orderstats),
                ("obstats", self.client.fetch_obstats, self.repo.save_obstats, normalize_obstats),
                ("alerts", self.client.fetch_alerts, self.repo.save_alerts, normalize_alerts),
                ("hi2", self.client.fetch_hi2, self.repo.save_hi2, normalize_hi2),
            ):
                try:
                    rows = fetcher(secid=secid, date_from=date_from, date_till=date_till)
                    counts[name] = saver(normalizer(rows))
                except Exception as exc:
                    _LOG.warning(
                        f"backfill_{name}_failed",
                        extra={"secid": secid, "error": str(exc)},
                    )
                    counts[name] = 0
        else:
            counts.update(
                {"tradestats": 0, "orderstats": 0, "obstats": 0, "alerts": 0, "hi2": 0}
            )

        counts["candles"] = self._backfill_candles(secid, date_from, date_till)
        _LOG.info(
            "backfill_ticker_range_done",
            extra={"secid": secid, "from": str(date_from), "till": str(date_till), **counts},
        )
        return counts

    def backfill_universe_range(
        self,
        universe: Iterable[str],
        date_from: date,
        date_till: date,
    ) -> Dict[str, Dict[str, int]]:
        out: Dict[str, Dict[str, int]] = {}
        for secid in universe:
            out[secid] = self.backfill_ticker_range(secid, date_from, date_till)
        return out
