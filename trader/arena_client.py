"""
MoexTrade AI — ArenaGo API Client
Handles order submission, position/trade queries, and error handling.
"""

import time
from typing import Any, Optional

import requests

import config
from logger_setup import log


class ArenaGoClient:
    """Client for the ArenaGo trading platform API."""

    MAX_RETRIES = 3

    def __init__(self):
        self.base_url = config.ARENA_BASE_URL
        self.token = config.ARENA_TOKEN
        self.bot_name = config.BOT_NAME
        self._daily_trade_count = 0
        self._last_trade_date = None
        self._session = requests.Session()
        self._session.headers.update({"Connection": "keep-alive"})
        self._cache: dict[str, tuple[float, Any]] = {}
        self._cache_ttl = float(config.ARENA_HTTP_CACHE_TTL_SEC)
        self._last_error_logged = 0.0

    @property
    def headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": self.token,
        }

    def _reset_daily_counter(self):
        from datetime import datetime

        today = datetime.now().strftime("%Y-%m-%d")
        if self._last_trade_date != today:
            self._daily_trade_count = 0
            self._last_trade_date = today

    def _cache_get(self, key: str) -> Any | None:
        if key not in self._cache:
            return None
        ts, val = self._cache[key]
        if time.time() - ts < self._cache_ttl:
            return val
        return None

    def _cache_set(self, key: str, val: Any) -> None:
        self._cache[key] = (time.time(), val)

    def _get_json(self, path: str, cache_key: str | None = None) -> Any:
        if cache_key:
            cached = self._cache_get(cache_key)
            if cached is not None:
                return cached

        url = f"{self.base_url}{path}"
        last_err: Exception | None = None
        for attempt in range(self.MAX_RETRIES):
            try:
                resp = self._session.get(
                    url, headers=self.headers, timeout=15
                )
                resp.raise_for_status()
                data = resp.json()
                if cache_key:
                    self._cache_set(cache_key, data)
                return data
            except requests.RequestException as e:
                last_err = e
                if attempt < self.MAX_RETRIES - 1:
                    time.sleep(2**attempt)
        if cache_key:
            stale = self._cache.get(cache_key)
            if stale is not None:
                log.warning("ArenaGo %s failed — using stale cache", path)
                return stale[1]
        now = time.time()
        if now - self._last_error_logged > 5:
            log.error("ArenaGo GET %s failed: %s", path, last_err)
            self._last_error_logged = now
        return None

    def submit_order(
        self,
        direction: str,
        secid: str,
        quantity: int,
        bot: str = None,
    ) -> dict:
        self._reset_daily_counter()

        if self._daily_trade_count >= config.HARD_DAILY_TRADE_LIMIT:
            log.warning(
                f"Daily trade limit reached ({config.HARD_DAILY_TRADE_LIMIT})"
            )
            return {"error": "INTERNAL: Daily trade limit reached"}

        if bot is None:
            bot = self.bot_name

        payload = {
            "direction": direction,
            "secid": secid,
            "quantity": quantity,
            "bot": bot,
        }

        log.info(
            f"Submitting order: {direction} {secid} x{quantity} (bot={bot})"
        )

        for attempt in range(self.MAX_RETRIES):
            try:
                resp = self._session.post(
                    f"{self.base_url}/submit_order",
                    json=payload,
                    headers=self.headers,
                    timeout=15,
                )
                result = resp.json()

                if result.get("success"):
                    self._daily_trade_count += 1
                    self._cache = {
                        k: v
                        for k, v in self._cache.items()
                        if not k.startswith(("trades:", "positions:", "bots"))
                    }
                    log.info(
                        f"Order executed: {direction} {secid} x{quantity} "
                        f"@ {result.get('price')} | "
                        f"Value: {result.get('order_value')} | "
                        f"Cash left: {result.get('remaining_cash')}"
                    )
                else:
                    error = result.get("error", "Unknown error")
                    log.warning(f"Order rejected: {error}")

                return result

            except requests.RequestException as e:
                wait = 2**attempt
                log.error(
                    f"Order request failed (attempt {attempt + 1}/{self.MAX_RETRIES}): {e}. "
                    f"Retrying in {wait}s..."
                )
                time.sleep(wait)

        return {"error": "INTERNAL: All retry attempts failed"}

    def buy(self, secid: str, quantity: int) -> dict:
        return self.submit_order("B", secid, quantity)

    def sell(self, secid: str, quantity: int) -> dict:
        return self.submit_order("S", secid, quantity)

    def get_trades(self, portfolio: str = None) -> list:
        if portfolio is None:
            portfolio = self.bot_name
        cache_key = f"trades:{portfolio}"
        trades = self._get_json(f"/trades/{portfolio}", cache_key=cache_key)
        if isinstance(trades, list):
            log.debug(f"Retrieved {len(trades)} trades for '{portfolio}'")
            return trades
        if trades is not None:
            log.warning(f"Unexpected trades response: {trades}")
        return []

    def get_positions(self, portfolio: str = None) -> list:
        if portfolio is None:
            portfolio = self.bot_name
        cache_key = f"positions:{portfolio}"
        positions = self._get_json(f"/positions/{portfolio}", cache_key=cache_key)
        if isinstance(positions, list):
            log.debug(f"Retrieved {len(positions)} positions for '{portfolio}'")
            return positions
        if positions is not None:
            log.warning(f"Unexpected positions response: {positions}")
        return []

    def get_bots(self) -> list:
        bots = self._get_json("/bots", cache_key="bots")
        if isinstance(bots, list):
            for bot in bots:
                log.debug(
                    f"Bot '{bot.get('name')}': "
                    f"cash={bot.get('cash_balance', 'N/A')}"
                )
            return bots
        if bots is not None:
            log.warning(f"Unexpected bots response: {bots}")
        return []

    def get_cash_balance(self) -> Optional[float]:
        bots = self.get_bots()
        for bot in bots:
            if bot.get("name") == self.bot_name:
                return bot.get("cash_balance")
        return None
