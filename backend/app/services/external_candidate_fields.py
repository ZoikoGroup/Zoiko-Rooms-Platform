"""Canonical candidate fields for feed-ingested opportunities (ZR-EXT-API-001 SS7.2).

Helpers the partner-feed path uses to stamp the room taxonomy, freshness and
provenance on an ``ExternalOpportunity``, to drop fixture records (SR-05) and to merge
the same listing arriving through two feeds into ONE candidate that keeps both
provenance records (SR-11). Nothing here invents a value: an unknown stays UNKNOWN.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.external_search import ExternalOpportunity, SourceRightRegistry
from app.services.external_inventory import canonical_key, classify_scope

_STATUSES = ("ACTIVE", "INACTIVE", "UNKNOWN")
_AVAILABILITY = ("UNCONFIRMED", "VERIFIED_AVAILABLE", "UNAVAILABLE")
_FIXTURE_KEYS = ("is_test", "is_fixture", "fixture", "test_record")


def is_fixture(item: dict[str, Any]) -> bool:
    """Test/sandbox rows must never count as live source proof (SR-05)."""
    return any(bool(item.get(k)) for k in _FIXTURE_KEYS)


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def key_for(item: dict[str, Any], scope: str, src: SourceRightRegistry) -> str | None:
    # The address is hashed, never stored, but it is still source data: only a source that
    # permits the exact address may contribute it to matching.
    if "exact_address" not in set(src.permitted_fields or []):
        return None
    return canonical_key(
        item.get("exact_address"), scope=scope, price_minor=item.get("price_minor"), room_type=item.get("room_type")
    )


def scope_for(item: dict[str, Any], src: SourceRightRegistry) -> str:
    return classify_scope(
        item.get("room_type"),
        item.get("bedrooms"),
        asserted=item.get("inventory_scope"),
        source_has_room_records=bool(src.includes_room_unit_records),
    )


def apply_canonical_fields(
    opp: ExternalOpportunity, item: dict[str, Any], src: SourceRightRegistry, now: datetime | None = None
) -> None:
    now = now or datetime.now(timezone.utc)
    external_id = str(item.get("external_id", "")).strip()
    scope = scope_for(item, src)
    status = str(item.get("listing_status") or "ACTIVE").upper()
    availability = str(item.get("room_availability") or "UNCONFIRMED").upper()
    seen = _parse_time(item.get("last_seen_at")) or now

    opp.source_listing_id = external_id[:120] or None
    opp.inventory_scope = scope
    opp.listing_status = status if status in _STATUSES else "UNKNOWN"
    # A room is "verified available" only on an explicit assertion from a source registered
    # for room-level records; a whole property can never be (SS7.2).
    if availability not in _AVAILABILITY or (
        availability == "VERIFIED_AVAILABLE" and not (src.includes_room_unit_records and scope in ("ROOM", "BED_SPACE", "SHARED_ROOM"))
    ):
        availability = "UNCONFIRMED"
    opp.room_availability = availability
    opp.availability_confirmed_at = now if availability == "VERIFIED_AVAILABLE" else None
    opp.source_last_seen_at = seen
    opp.canonical_key = key_for(item, scope, src)
    opp.provenance = [{"source_id": src.source_id, "source_listing_id": external_id, "last_seen_at": seen.isoformat()}]


def find_canonical_match(db: Session, key: str | None, source_id: str) -> ExternalOpportunity | None:
    """The same physical listing already held from ANOTHER source."""
    if not key:
        return None
    return db.scalar(
        select(ExternalOpportunity)
        .where(ExternalOpportunity.canonical_key == key, ExternalOpportunity.source_id != source_id)
        .order_by(ExternalOpportunity.id)
        .limit(1)
    )


def merge_provenance(canonical: ExternalOpportunity, src: SourceRightRegistry, item: dict[str, Any], now: datetime | None = None) -> None:
    """Record that another feed carries this listing. The first feed's rules and fields
    stay in force; the second feed adds provenance only, never data."""
    now = now or datetime.now(timezone.utc)
    external_id = str(item.get("external_id", "")).strip()
    entries = [dict(e) for e in (canonical.provenance or [])]
    for entry in entries:
        if entry.get("source_id") == src.source_id and entry.get("source_listing_id") == external_id:
            entry["last_seen_at"] = (_parse_time(item.get("last_seen_at")) or now).isoformat()
            canonical.provenance = entries
            return
    entries.append({
        "source_id": src.source_id, "source_listing_id": external_id,
        "last_seen_at": (_parse_time(item.get("last_seen_at")) or now).isoformat(),
    })
    canonical.provenance = entries
