"""Alert watcher entrypoint."""

from __future__ import annotations

import asyncio

from alerting.alert_watcher import AlertWatcher
from logger_setup import log


async def _main() -> None:
    watcher = AlertWatcher()
    log.info("alert watcher_main started")
    while True:
        try:
            await watcher.check_active_alerts()
        except Exception as exc:
            log.error(f"alert watcher error: {exc}", exc_info=True)
        await asyncio.sleep(max(5, int(__import__("config").ALERT_WATCH_INTERVAL_SECONDS)))


def main() -> None:
    asyncio.run(_main())


if __name__ == "__main__":
    main()
