"""
MoexTrade AI — Market Data Provider
Fetches real-time and historical data from MOEX ISS API.
"""

import time
from datetime import datetime, timedelta
from typing import Iterable, Optional

import requests

import config
from logger_setup import log


class MarketDataProvider:
    """Provides market data from MOEX ISS API with caching and batch quotes."""

    MAX_RETRIES = 3
    _MD_COLUMNS = (
        "SECID,LAST,OPEN,HIGH,LOW,VOLTODAY,VALTODAY,"
        "UPDATETIME,CHANGE,LASTTOPREVPRICE"
    )

    def __init__(self):
        self._cache: dict[str, tuple[float, dict]] = {}
        self._cache_ttl = float(config.MOEX_ISS_CACHE_TTL_SEC)
        self._batch_cache: tuple[float, dict[str, dict]] | None = None
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0
        self._session = requests.Session()
        self._session.headers.update({"Connection": "keep-alive"})

    def _circuit_open(self) -> bool:
        if time.time() < self._circuit_open_until:
            return True
        return False

    def _record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= 3:
            self._circuit_open_until = time.time() + 60
            log.warning(
                "MOEX ISS circuit open 60s after %s failures — using cache only",
                self._consecutive_failures,
            )

    def _record_success(self) -> None:
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0

    def _get(self, url: str, params: dict | None = None) -> dict:
        """Make a GET request to MOEX ISS API with retry and backoff."""
        if self._circuit_open():
            return {}
        for attempt in range(self.MAX_RETRIES):
            try:
                resp = self._session.get(url, params=params, timeout=30)
                resp.raise_for_status()
                self._record_success()
                return resp.json()
            except requests.RequestException as e:
                wait = 2**attempt
                if attempt < self.MAX_RETRIES - 1:
                    log.warning(
                        "MOEX ISS request failed (attempt %s/%s): %s. Retrying in %ss...",
                        attempt + 1,
                        self.MAX_RETRIES,
                        e,
                        wait,
                    )
                    time.sleep(wait)
                else:
                    self._record_failure()
                    log.error(
                        "MOEX ISS request failed after %s attempts: %s",
                        self.MAX_RETRIES,
                        e,
                    )
        return {}

    def _get_cached(self, cache_key: str, url: str, params: dict | None = None) -> dict:
        now = time.time()
        if cache_key in self._cache:
            ts, data = self._cache[cache_key]
            if now - ts < self._cache_ttl and data:
                return data
        data = self._get(url, params)
        if data:
            self._cache[cache_key] = (now, data)
        elif cache_key in self._cache:
            _, stale = self._cache[cache_key]
            if stale:
                log.warning("MOEX ISS: serving stale cache for %s", cache_key)
                return stale
        return data

    def _parse_marketdata_block(self, data: dict) -> dict[str, dict]:
        out: dict[str, dict] = {}
        try:
            md = data["marketdata"]
            columns = md["columns"]
            for row in md["data"]:
                rec = dict(zip(columns, row))
                secid = rec.get("SECID")
                if not secid:
                    continue
                if rec.get("LAST") is None:
                    continue
                out[str(secid).upper()] = rec
        except (KeyError, IndexError, TypeError) as e:
            log.error("Failed to parse MOEX marketdata block: %s", e)
        return out

    def _fetch_board_marketdata_batch(self) -> dict[str, dict]:
        """Single ISS request for all TQBR marketdata (filters to tracked tickers)."""
        url = (
            f"{config.MOEX_ISS_BASE_URL}/engines/stock/markets/shares"
            f"/boards/TQBR/securities.json"
        )
        params = {
            "iss.meta": "off",
            "iss.only": "marketdata",
            "marketdata.columns": self._MD_COLUMNS,
        }
        data = self._get_cached("board_tqbr_marketdata", url, params)
        if not data:
            return {}
        all_rows = self._parse_marketdata_block(data)
        want = {s.upper() for s in config.TICKERS}
        return {k: v for k, v in all_rows.items() if k in want}

    def _get_batch_prices_cached(self) -> dict[str, dict]:
        now = time.time()
        if self._batch_cache is not None:
            ts, data = self._batch_cache
            if now - ts < self._cache_ttl and data:
                return data
        if self._circuit_open() and self._batch_cache is not None:
            return self._batch_cache[1]
        data = self._fetch_board_marketdata_batch()
        if data:
            self._batch_cache = (now, data)
        elif self._batch_cache is not None:
            log.warning("MOEX ISS batch failed — using stale batch cache")
            return self._batch_cache[1]
        return data

    def get_current_price(self, secid: str) -> Optional[dict]:
        secid = secid.upper()
        if config.MOEX_ISS_BATCH_PRICES:
            batch = self._get_batch_prices_cached()
            if secid in batch:
                return batch[secid]
        return self._get_current_price_single(secid)

    def _get_current_price_single(self, secid: str) -> Optional[dict]:
        url = (
            f"{config.MOEX_ISS_BASE_URL}/engines/stock/markets/shares"
            f"/boards/TQBR/securities/{secid}.json"
        )
        params = {
            "iss.meta": "off",
            "iss.only": "marketdata",
            "marketdata.columns": self._MD_COLUMNS,
        }
        delay = float(config.MOEX_ISS_REQUEST_DELAY_SEC)
        if delay > 0:
            time.sleep(delay)
        data = self._get_cached(f"price_{secid}", url, params)
        if not data:
            return None
        parsed = self._parse_marketdata_block(data)
        row = parsed.get(secid.upper())
        if row is None:
            log.warning("%s: no LAST price (market closed?)", secid)
        return row

    def get_all_prices(self, secids: Iterable[str] | None = None) -> dict:
        """
        Current marketdata for tracked tickers.
        secids: optional subset (wake cycle); defaults to config.TICKERS.
        Uses one batch ISS request when MOEX_ISS_BATCH_PRICES=true.
        """
        want = [s.upper() for s in (secids or config.TICKERS)]
        want_set = set(want)
        if not want_set:
            return {}

        if config.MOEX_ISS_BATCH_PRICES:
            batch = self._get_batch_prices_cached()
            prices = {s: batch[s] for s in want if s in batch}
            missing = want_set - set(prices)
            if missing and not self._circuit_open():
                for secid in sorted(missing):
                    row = self._get_current_price_single(secid)
                    if row:
                        prices[secid] = row
            return prices

        prices = {}
        for secid in want:
            row = self.get_current_price(secid)
            if row:
                prices[secid] = row
        return prices

    def get_candles(
        self,
        secid: str,
        interval: int = None,
        from_date: str = None,
        to_date: str = None,
    ) -> list[dict]:
        """
        Deprecated: use MoexTradingAgent ``GET /candles/{secid}`` via TechAdvisorClient.

        OHLCV is stored in tech_agent.sqlite3 (multi-interval, 10 trading days retention).
        team-13 should only use MarketDataProvider for live quotes.
        """
        if interval is None:
            interval = config.CANDLE_INTERVAL
        if from_date is None:
            from_date = (
                datetime.now() - timedelta(days=config.HISTORY_DAYS)
            ).strftime("%Y-%m-%d")
        if to_date is None:
            to_date = datetime.now().strftime("%Y-%m-%d")

        url = (
            f"{config.MOEX_ISS_BASE_URL}/engines/stock/markets/shares"
            f"/boards/TQBR/securities/{secid}/candles.json"
        )

        all_candles = []
        start = 0

        while True:
            params = {
                "from": from_date,
                "till": to_date,
                "interval": interval,
                "start": start,
                "iss.meta": "off",
            }
            data = self._get(url, params)
            if not data:
                break

            try:
                candles_block = data["candles"]
                columns = candles_block["columns"]
                rows = candles_block["data"]
                if not rows:
                    break

                for row in rows:
                    candle = dict(zip(columns, row))
                    all_candles.append(candle)

                if len(rows) < 500:
                    break
                start += len(rows)
            except (KeyError, IndexError) as e:
                log.error(f"Failed to parse candles for {secid}: {e}")
                break

        log.debug(f"Loaded {len(all_candles)} candles for {secid} (interval={interval})")
        return all_candles

    def get_history(
        self, secid: str, from_date: str = None, to_date: str = None
    ) -> list[dict]:
        """
        Get daily historical data for a security.
        Returns list of dicts with keys: TRADEDATE, OPEN, LOW, HIGH, CLOSE, VOLUME, etc.
        """
        if from_date is None:
            from_date = (
                datetime.now() - timedelta(days=config.HISTORY_DAYS)
            ).strftime("%Y-%m-%d")
        if to_date is None:
            to_date = datetime.now().strftime("%Y-%m-%d")

        url = (
            f"{config.MOEX_ISS_BASE_URL}/history/engines/stock/markets/shares"
            f"/boards/TQBR/securities/{secid}.json"
        )

        all_rows = []
        start = 0

        while True:
            params = {
                "from": from_date,
                "till": to_date,
                "start": start,
                "iss.meta": "off",
            }
            data = self._get(url, params)
            if not data:
                break

            try:
                history = data["history"]
                columns = history["columns"]
                rows = history["data"]
                if not rows:
                    break

                for row in rows:
                    all_rows.append(dict(zip(columns, row)))

                if len(rows) < 100:
                    break
                start += len(rows)
            except (KeyError, IndexError) as e:
                log.error(f"Failed to parse history for {secid}: {e}")
                break

        log.debug(f"Loaded {len(all_rows)} history rows for {secid}")
        return all_rows
