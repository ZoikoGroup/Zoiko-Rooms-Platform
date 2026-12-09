"""Hard monthly request budget for paid-after-a-limit APIs.

RentCast's Foundation plan includes 1,000 requests a month and then bills a per-request
overage fee. A cap here means the app simply stops calling the source for the rest of the month
instead of running up a bill. The count is kept in a small file so it survives restarts.
A cap of 0 turns the guard off.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import BACKEND_DIR

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()


def usage_path() -> Path:
    return Path(BACKEND_DIR) / "data" / "source_usage.json"


def _month(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def _load() -> dict:
    try:
        return json.loads(usage_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def used(source_id: str, now: datetime | None = None) -> int:
    return int(_load().get(_month(now), {}).get(source_id, 0))


def try_consume(source_id: str, cap: int, now: datetime | None = None) -> bool:
    """Count one request and return True, or return False (counting nothing) when the cap
    for this month is already reached."""
    if cap <= 0:
        return True
    with _LOCK:
        data = _load()
        month = _month(now)
        count = int(data.get(month, {}).get(source_id, 0))
        if count >= cap:
            logger.warning("%s monthly request cap (%s) reached; not calling it", source_id, cap)
            return False
        # Only the current month is kept, so the file never grows.
        data = {month: {**data.get(month, {}), source_id: count + 1}}
        path = usage_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
        return True
