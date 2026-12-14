"""Signed source change events (ZR-EXT-API-001 SS9, SR-10, SR-23).

A source (a partner feed or an agency platform) tells us a listing changed or was
removed. The event is trusted only when it carries a valid HMAC over
``<timestamp>.<raw body>`` made with that source's own secret, inside the timestamp
tolerance. Then:

* replays are no-ops (``source_event_receipts`` is unique per source and event id);
* an event older than what we already hold is ignored, so a late delivery cannot undo
  newer data (conflict control);
* a webhook never creates a listing: an unknown listing is reported, not invented;
* a removal (or "no longer available") takes the candidate down, revokes any
  introduction not yet redeemed and ends the case as UNAVAILABLE. Removals are honoured
  even from a suspended source, because that is the safe direction.

The secret is read from the environment variable named in the registry row
(``webhook_secret_env``); none set means every event is rejected.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.external_release import ExternalConversionCase, IntroductionRelease
from app.models.external_search import ExternalOpportunity, SourceEventReceipt, SourceRightRegistry
from app.services.audit_ext import log_external_search_event
from app.services.esign_webhook import TOLERANCE_SECONDS, WebhookRejected, _parse_header, sign
from app.services.external_candidate_fields import _parse_time
from app.services.partner_feeds import _apply_fields

CHANGED, REMOVED = "source.listing.changed", "source.listing.removed"
EVENT_TYPES = (CHANGED, REMOVED)
_STATUSES = ("ACTIVE", "INACTIVE", "UNKNOWN")
_AVAILABILITY = ("UNCONFIRMED", "VERIFIED_AVAILABLE", "UNAVAILABLE")


def load_source(db: Session, source_id: str) -> SourceRightRegistry | None:
    return db.query(SourceRightRegistry).filter_by(source_id=source_id).first()


def verify_signature(src: SourceRightRegistry | None, header: str | None, body: bytes, *, now: float | None = None) -> None:
    secret = os.environ.get(src.webhook_secret_env, "") if src is not None and src.webhook_secret_env else ""
    if not secret:
        raise WebhookRejected("WEBHOOK_NOT_CONFIGURED")
    ts, provided = _parse_header(header)
    if abs((now if now is not None else time.time()) - ts) > TOLERANCE_SECONDS:
        raise WebhookRejected("TIMESTAMP_OUT_OF_TOLERANCE")
    if not hmac.compare_digest(sign(secret, ts, body), provided):
        raise WebhookRejected("SIGNATURE_INVALID")


def _find(db: Session, source_id: str, listing_id: str) -> ExternalOpportunity | None:
    dedupe = hashlib.sha256(f"{source_id}:{listing_id}".encode()).hexdigest()
    return db.query(ExternalOpportunity).filter_by(dedupe_hash=dedupe).first()


def revoke_pending_introductions(db: Session, opp: ExternalOpportunity, now: datetime) -> int:
    """Expire every unredeemed introduction token for this candidate's cases (SR-10)."""
    revoked = 0
    for case in db.query(ExternalConversionCase).filter_by(opportunity_id=opp.id):
        for rel in db.query(IntroductionRelease).filter_by(case_id=case.id, used_at=None):
            exp = rel.expires_at if rel.expires_at.tzinfo else rel.expires_at.replace(tzinfo=timezone.utc)
            if exp > now:
                rel.expires_at = now
                revoked += 1
    return revoked


def purge_listing_copies(db: Session, opp: ExternalOpportunity) -> None:
    """Remove the stored and in-memory copies of a withdrawn listing so no search can show it again."""
    from sqlalchemy import delete

    from app.models.external_search import ExternalListingCache
    from app.services import external_providers

    listing_id = opp.source_listing_id
    if not listing_id:
        return
    db.execute(delete(ExternalListingCache).where(
        ExternalListingCache.source_id == opp.source_id, ExternalListingCache.external_id == listing_id[:200]
    ))
    external_providers.forget(opp.source_id, listing_id)


def take_down(db: Session, opp: ExternalOpportunity, now: datetime | None = None) -> int:
    """Mark a candidate gone, revoke pending disclosure and end its case. Returns revocations."""
    from app.services.external_case_sync import sync_case

    now = now or datetime.now(timezone.utc)
    from app.services.external_evidence import record_availability

    record_availability(db, opp, "UNAVAILABLE", source="SOURCE_EVENT", at=now)
    opp.listing_status, opp.room_availability = "INACTIVE", "UNAVAILABLE"
    opp.availability_confirmed_at = None
    purge_listing_copies(db, opp)  # ZR-EXT-DQ-001 T35: a delisted room leaves every stored copy
    if opp.status in ("EXTERNAL_DISCOVERED", "OUTREACH_PENDING"):
        opp.status = "BLOCKED"  # hidden from search for everyone
    revoked = revoke_pending_introductions(db, opp, now)
    case = db.query(ExternalConversionCase).filter_by(opportunity_id=opp.id).first()
    if case is not None:
        sync_case(db, opp, case)
    db.flush()
    return revoked


def apply_event(db: Session, src: SourceRightRegistry, body: bytes) -> str:
    """Apply a verified event: ``applied`` | ``duplicate`` | ``stale_ignored`` | ``unknown_listing``."""
    try:
        event = json.loads(body)
        event_id, etype = str(event["event_id"])[:120], str(event["type"])
        listing_id = str(event["source_listing_id"]).strip()
    except (ValueError, KeyError, TypeError):
        raise WebhookRejected("PAYLOAD_INVALID")
    if etype not in EVENT_TYPES or not listing_id or not event_id:
        raise WebhookRejected("PAYLOAD_INVALID")
    data: dict[str, Any] = event.get("data") if isinstance(event.get("data"), dict) else {}
    now = datetime.now(timezone.utc)

    if db.query(SourceEventReceipt.id).filter_by(source_id=src.source_id, event_id=event_id).first():
        return "duplicate"
    if etype == CHANGED and src.status != "ACTIVE":
        raise WebhookRejected("SOURCE_NOT_ACTIVE")

    opp = _find(db, src.source_id, listing_id)
    occurred = _parse_time(event.get("occurred_at")) or now
    suppressed_at: datetime | None = None  # ZR-EXT-GATE-003 SS7.1: when the public surfaces stopped showing it
    if opp is None:
        outcome = "unknown_listing"
    elif opp.source_last_seen_at is not None and occurred < _parse_time(opp.source_last_seen_at):
        outcome = "stale_ignored"
    elif etype == REMOVED or data.get("available") is False:
        take_down(db, opp, now)
        suppressed_at = datetime.now(timezone.utc)
        opp.source_last_seen_at = occurred
        outcome = "applied"
    else:
        _apply_fields(opp, data, src)  # only fields the source permits
        status = str(data.get("listing_status") or "").upper()
        if status in _STATUSES:
            opp.listing_status = status
        availability = str(data.get("room_availability") or "").upper()
        if availability in _AVAILABILITY and not (availability == "VERIFIED_AVAILABLE" and not src.includes_room_unit_records):
            from app.services.external_evidence import record_availability

            record_availability(db, opp, availability, source="SOURCE_EVENT", at=occurred)  # before the change: sees the conflict
            opp.room_availability = availability
            opp.availability_confirmed_at = occurred if availability == "VERIFIED_AVAILABLE" else None
        opp.source_last_seen_at, opp.discovered_at = occurred, now  # restarts the freshness clock
        outcome = "applied"

    try:
        with db.begin_nested():
            db.add(SourceEventReceipt(source_id=src.source_id, event_id=event_id, event_type=etype, outcome=outcome, received_at=now,
                                      occurred_at=occurred, public_suppressed_at=suppressed_at))
    except IntegrityError:
        return "duplicate"  # a concurrent delivery of the same event won the race
    log_external_search_event(
        db, action=f"source_event.{outcome}", resource_type="source_event", resource_id=src.source_id,
        correlation_id=event_id, reason=f"type={etype};listing={hashlib.sha256(listing_id.encode()).hexdigest()[:12]}",
    )
    return outcome
