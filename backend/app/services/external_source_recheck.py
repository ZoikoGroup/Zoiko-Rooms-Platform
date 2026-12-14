"""Ask the source again about ONE room (RentCast ``GET /listings/rental/long-term/{id}``).

An "active" advert in a stored search can be months old. This looks at the single listing now and reads its
``status`` (Active / Inactive), ``removedDate``, ``lastSeenDate`` and ``daysOnMarket``. It can only RULE A ROOM OUT:
an Active answer means the source still lists it, not that anyone can rent it (ZR-EXT-DQ-001 SS4.2). Only the
owner confirms availability.

* Inactive: the room is taken down the same way a source withdrawal is: availability recorded
  as UNAVAILABLE, any introduction not yet used is revoked, stored copies are purged, the card is hidden.
* Active: the source's last-seen date is kept; nothing is upgraded.

At most one request, and none when the source is switched off, not allowed, over its monthly allowance, or its
circuit breaker is open. Never raises into the caller; nothing personal is logged.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services import source_budget
from app.services.source_health import health as source_health
from app.services.external_candidate_fields import _parse_time
from app.services.source_health import parse_retry_after
from app.services.source_licence import QUERY, evaluate_use
from app.services.source_rights_registry import registry

logger = logging.getLogger(__name__)

SOURCE_ID = "rentcast"
ACTIVE, INACTIVE, NOT_FOUND = "ACTIVE", "INACTIVE", "NOT_FOUND"
DISABLED, NOT_CONFIGURED, NOT_ALLOWED, BUDGET_EXHAUSTED, UNAVAILABLE_SOURCE, ERROR, WRONG_SOURCE = (
    "DISABLED", "NOT_CONFIGURED", "NOT_ALLOWED", "BUDGET_EXHAUSTED", "SOURCE_UNAVAILABLE", "ERROR", "WRONG_SOURCE")


@dataclass
class RecheckResult:
    status: str
    request_made: bool = False
    last_seen_at: datetime | None = None
    removed_at: datetime | None = None
    days_on_market: int | None = None
    reasons: tuple[str, ...] = ()

    @property
    def gone(self) -> bool:
        # Only the source's own "Inactive" says a room was withdrawn. The source keeps removed listings (status
        # Inactive, with a removedDate), so a 404 means this id was not recognised, not that the room is gone.
        return self.status == INACTIVE


def _item_url(external_id: str) -> str:
    # RentCast ids contain commas ("2005-Arborside-Dr,-Austin,-TX-78754") and the docs show them literally; a
    # percent-encoded comma is not recognised and answers 404. Everything else unusual is still encoded.
    return f"{settings.rentcast_api_url.rstrip('/')}/{quote(external_id, safe=',-._~')}"


def fetch_status(external_id: str, *, client: httpx.Client | None = None, now: datetime | None = None) -> RecheckResult:
    """One source request for one listing. No database access."""
    now = now or datetime.now(timezone.utc)
    if not settings.rentcast_api_key:
        return RecheckResult(NOT_CONFIGURED)
    blockers = evaluate_use(registry.get(SOURCE_ID), purpose=QUERY, now=now)
    if blockers:
        return RecheckResult(NOT_ALLOWED, reasons=tuple(blockers))
    if not source_health.allow(SOURCE_ID):
        return RecheckResult(UNAVAILABLE_SOURCE)
    if not source_budget.try_consume(SOURCE_ID, settings.rentcast_monthly_request_cap, now):
        return RecheckResult(BUDGET_EXHAUSTED)
    own = client is None
    http = client or httpx.Client(timeout=settings.external_listing_timeout_seconds, follow_redirects=False)
    try:
        res = http.get(_item_url(external_id), headers={"X-Api-Key": settings.rentcast_api_key, "Accept": "application/json"})
        if res.status_code == 404:  # this id was not recognised: nothing is known about the room
            source_health.record_success(SOURCE_ID)
            return RecheckResult(NOT_FOUND, request_made=True)
        res.raise_for_status()
        body: Any = res.json()
        source_health.record_success(SOURCE_ID)
        if not isinstance(body, dict):
            return RecheckResult(ERROR, request_made=True, reasons=("UNEXPECTED_RESPONSE",))
        status = str(body.get("status") or "").strip().lower()
        days = body.get("daysOnMarket")
        return RecheckResult(
            ACTIVE if status == "active" else INACTIVE if status == "inactive" else ERROR, request_made=True,
            last_seen_at=_parse_time(body.get("lastSeenDate")), removed_at=_parse_time(body.get("removedDate")),
            days_on_market=int(days) if isinstance(days, (int, float)) and not isinstance(days, bool) else None,
            reasons=() if status in ("active", "inactive") else ("UNKNOWN_STATUS",),
        )
    except httpx.HTTPStatusError as exc:
        source_health.record_failure(SOURCE_ID, status_code=exc.response.status_code,
                                     retry_after=parse_retry_after(exc.response.headers.get("Retry-After")))
        return RecheckResult(ERROR, request_made=True, reasons=(f"HTTP_{exc.response.status_code}",))
    except Exception as exc:  # noqa: BLE001 - a failed recheck changes nothing
        source_health.record_failure(SOURCE_ID)
        logger.warning("source recheck failed: %s", type(exc).__name__)
        return RecheckResult(ERROR, request_made=True, reasons=(type(exc).__name__,))
    finally:
        if own:
            http.close()


def apply_to_opportunity(db: Session, opp: Any, result: RecheckResult, now: datetime | None = None) -> None:
    """Record what the source said. A removal takes the candidate down; an active answer only refreshes last-seen."""
    from app.services.source_events import take_down

    now = now or datetime.now(timezone.utc)
    if result.gone:
        take_down(db, opp, now)
        if result.last_seen_at:
            opp.source_last_seen_at = result.last_seen_at
    elif result.status == ACTIVE:
        opp.listing_status = "ACTIVE"
        if result.last_seen_at:
            opp.source_last_seen_at = result.last_seen_at
    db.flush()


def purge_stored_copy(db: Session, source_id: str, external_id: str) -> None:
    """A withdrawn room that has no candidate (a customer who has not signed up) still has a stored search copy."""
    from app.models.external_search import ExternalListingCache
    from app.services import external_providers

    db.execute(delete(ExternalListingCache).where(
        ExternalListingCache.source_id == source_id, ExternalListingCache.external_id == external_id[:200]))
    external_providers.forget(source_id, external_id)
