"""Session debug NDJSON logger (debug mode only)."""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, Optional

_DEBUG_LOG = os.environ.get(
    "CURSOR_DEBUG_LOG",
    "/Users/piledreke/Project/.cursor/debug-5c2ed3.log",
)
_SESSION = os.environ.get("CURSOR_DEBUG_SESSION", "5c2ed3")


def debug_log(
    location: str,
    message: str,
    data: Optional[Dict[str, Any]] = None,
    *,
    hypothesis_id: str = "",
    run_id: str = "prefill",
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
        with open(_DEBUG_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass
    # #endregion
