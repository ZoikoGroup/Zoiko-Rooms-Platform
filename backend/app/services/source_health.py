"""Per-source circuit breaker and 429 back-off (ZR-EXT-API-001 SR-18).

A source that is failing or rate limiting is left alone for a while instead of being
hammered, and an outage never turns into invented availability: callers get "no
candidates", the same as any other provider failure. State is per process, which is
the right scope for a breaker (each instance protects its own outbound budget).
A hard stop that must hold across instances is the registry ``kill_switch``.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

FAILURE_THRESHOLD = 3
BASE_COOLDOWN_SECONDS = 60.0
MAX_COOLDOWN_SECONDS = 15 * 60.0
MAX_RETRY_AFTER_SECONDS = 60 * 60.0


class SourceHealth:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._failures: dict[str, int] = {}
        self._trips: dict[str, int] = {}
        self._open_until: dict[str, float] = {}

    def allow(self, source_id: str) -> bool:
        """False while the breaker is open. After the cooldown one call is let through."""
        with self._lock:
            until = self._open_until.get(source_id)
            if until is None:
                return True
            if self._clock() >= until:
                del self._open_until[source_id]  # half-open: next failure re-opens immediately
                self._failures[source_id] = FAILURE_THRESHOLD - 1
                return True
            return False

    def record_success(self, source_id: str) -> None:
        with self._lock:
            self._failures.pop(source_id, None)
            self._trips.pop(source_id, None)
            self._open_until.pop(source_id, None)

    def record_failure(
        self, source_id: str, *, status_code: int | None = None, retry_after: float | None = None
    ) -> None:
        with self._lock:
            if status_code == 429:
                wait = min(max(retry_after or BASE_COOLDOWN_SECONDS, 1.0), MAX_RETRY_AFTER_SECONDS)
                self._open_until[source_id] = self._clock() + wait
                return
            count = self._failures.get(source_id, 0) + 1
            self._failures[source_id] = count
            if count >= FAILURE_THRESHOLD:
                trips = self._trips.get(source_id, 0)
                wait = min(BASE_COOLDOWN_SECONDS * (2 ** trips), MAX_COOLDOWN_SECONDS)
                self._trips[source_id] = trips + 1
                self._open_until[source_id] = self._clock() + wait

    def state(self, source_id: str) -> str:
        with self._lock:
            until = self._open_until.get(source_id)
            return "OPEN" if until is not None and self._clock() < until else "CLOSED"

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._trips.clear()
            self._open_until.clear()


def parse_retry_after(value: str | None) -> float | None:
    """Retry-After in seconds; an HTTP date or junk is ignored (the default cooldown applies)."""
    try:
        return float(value) if value else None
    except ValueError:
        return None


health = SourceHealth()
