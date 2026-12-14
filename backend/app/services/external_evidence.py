"""Immutable observations and versioned availability assertions (ZR-EXT-DQ-001 SS5.1, SS8).

Two append-only records:

* ``record_observations``: one insert-only row per (source, listing, hash of what the source returned). A
  listing that changes gets a new row; one that does not change adds nothing. Only a hash is kept; the room
  itself, with its owner, contact and address, stays encrypted in the listing cache.
* ``record_availability``: one versioned row per availability statement about a candidate, with an expiry and a
  conflict flag. "Available" for a listing the source already withdrew is flagged, never silently applied.

Neither function raises into a caller: evidence recording must not break search or an inbound event.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Iterable
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_search import ExternalAvailabilityAssertion, ExternalObservation, ExternalOpportunity

logger = logging.getLogger(__name__)


def raw_hash(candidate) -> str:
    """Stable hash of everything the source returned for one room (``fetched_at`` is ours, so it is left out)."""
    data = {k: v for k, v in dataclasses.asdict(candidate).items() if k != "fetched_at"}
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def candidate_field_names() -> list[str]:
    from app.services.external_providers import ExternalCandidate

    return [f.name for f in dataclasses.fields(ExternalCandidate)]


def record_observations(db: Session, source_id: str, candidates: Iterable, now: datetime | None = None) -> int:
    """Append an observation for every room whose content is new. Returns how many rows were added."""
    now = now or datetime.now(timezone.utc)
    added = 0
    ingest_job = f"ing_{uuid4().hex[:16]}"
    try:
        from app.services.external_provenance import schema_fingerprint, source_environment

        schema_version = schema_fingerprint(candidate_field_names())
        for cand in candidates:
            listing_id = str(getattr(cand, "external_id", "") or "")[:200]
            if not listing_id:
                continue
            digest = raw_hash(cand)
            exists = db.scalar(
                select(ExternalObservation.id).where(
                    ExternalObservation.source_id == source_id,
                    ExternalObservation.source_listing_id == listing_id,
                    ExternalObservation.raw_hash == digest,
                )
            )
            if exists:
                continue
            db.add(ExternalObservation(
                source_id=source_id, source_listing_id=listing_id, raw_hash=digest,
                source_status="ACTIVE", retrieved_at=now, last_seen_at=now,
                source_environment=(env := source_environment(source_id, cand)),
                classification_state="SANDBOX_ONLY" if env == "SANDBOX" else "DISCOVERED_UNVERIFIED",
                schema_version=schema_version, ingest_job_id=ingest_job,
            ))
            added += 1
        db.flush()
    except Exception:  # noqa: BLE001 - evidence recording must not break a search
        logger.warning("recording external observations failed for %s", source_id, exc_info=True)
    return added


def record_availability(
    db: Session,
    opp: ExternalOpportunity,
    state: str,
    *,
    source: str,
    at: datetime | None = None,
) -> ExternalAvailabilityAssertion | None:
    """Append the next versioned assertion for ``opp``. A positive assertion expires after the confirmation TTL.

    ``conflict_flag`` marks a contradiction with what is already known: a positive assertion for a listing the
    source has withdrawn (SS8.2 ``source_inactive + provider_says_available => REVIEW_CONFLICT``)."""
    at = at or datetime.now(timezone.utc)
    try:
        version = (db.scalar(
            select(func.max(ExternalAvailabilityAssertion.version)).where(
                ExternalAvailabilityAssertion.opportunity_id == opp.id
            )
        ) or 0) + 1
        positive = state == "VERIFIED_AVAILABLE"
        row = ExternalAvailabilityAssertion(
            opportunity_id=opp.id, version=version, state=state, source=source, confirmed_at=at,
            expires_at=at + timedelta(seconds=settings.external_availability_confirmation_ttl_seconds) if positive else None,
            conflict_flag=positive and (opp.listing_status == "INACTIVE" or opp.room_availability == "UNAVAILABLE"),
        )
        db.add(row)
        db.flush()
        return row
    except Exception:  # noqa: BLE001
        logger.warning("recording an availability assertion failed", exc_info=True)
        return None
