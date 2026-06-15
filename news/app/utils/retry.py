"""Tiny async retry helper with exponential backoff and jitter."""
from __future__ import annotations

import asyncio
import logging
import random
from typing import Awaitable, Callable, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


async def retry_async(
    func: Callable[[], Awaitable[T]],
    attempts: int = 3,
    base_delay: float = 0.5,
    max_delay: float = 8.0,
    op_name: str = "op",
) -> T:
    last_exc: Exception | None = None
    for attempt in range(1, max(1, attempts) + 1):
        try:
            return await func()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt >= attempts:
                logger.warning(
                    "retry_giveup",
                    extra={"op": op_name, "attempts": attempt, "error": str(exc)},
                )
                break
            delay = min(max_delay, base_delay * (2 ** (attempt - 1)))
            delay += random.uniform(0, base_delay)
            logger.info(
                "retry_attempt",
                extra={"op": op_name, "attempt": attempt, "next_delay_sec": round(delay, 2), "error": str(exc)},
            )
            await asyncio.sleep(delay)
    assert last_exc is not None
    raise last_exc
