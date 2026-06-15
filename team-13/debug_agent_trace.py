"""NDJSON debug trace for agent path audit (session 5c2ed3)."""

from __future__ import annotations

import json
import time
import traceback
from typing import Any

_LOG_PATH = "/Users/piledreke/Project/.cursor/debug-5c2ed3.log"
_SESSION = "5c2ed3"


def dbg(
    hypothesis_id: str,
    location: str,
    message: str,
    data: dict[str, Any] | None = None,
    *,
    run_id: str = "audit",
) -> None:
    # #region agent log
    try:
        payload = {
            "sessionId": _SESSION,
            "runId": run_id,
            "hypothesisId": hypothesis_id,
            "location": location,
            "message": message,
            "data": data or {},
            "timestamp": int(time.time() * 1000),
        }
        with open(_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except OSError:
        pass
    # #endregion


def dbg_exception(
    hypothesis_id: str,
    location: str,
    exc: BaseException,
    *,
    run_id: str = "audit",
) -> None:
    dbg(
        hypothesis_id,
        location,
        type(exc).__name__,
        {
            "error": str(exc)[:500],
            "traceback": traceback.format_exc()[-1200:],
        },
        run_id=run_id,
    )
