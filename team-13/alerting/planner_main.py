"""Alert replanner entrypoint."""

from __future__ import annotations

import asyncio

from alerting.alert_replanner import AlertReplanner
from logger_setup import log


async def _main() -> None:
    replanner = AlertReplanner()
    await replanner.run_forever()


def main() -> None:
    log.info("alert planner_main starting")
    asyncio.run(_main())


if __name__ == "__main__":
    main()
