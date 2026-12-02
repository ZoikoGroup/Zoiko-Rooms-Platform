"""Orthogonal trust state of an external candidate (ZR-EXT-DQ-001 SS5.2, SS10.1, SS10.3).

Six independent dimensions, never one "trusted" flag: inventory kind, rights, property evidence, listing
authority, availability and contact. Each is derived from what is stored; nothing here grants a state.
``display_state`` is the only combined result and it is the most cautious reading: a card is VERIFIED_PARTNER
only when property AND authority evidence are both present, and a candidate is never bookable.

Pure functions over an ``ExternalOpportunity`` (or anything with the same attributes) and the source's registry
rule. Nothing returned contains a provider contact, an exact address or any owner data.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from app.core.config import settings
from app.services.external_inventory import (
    BED_SPACE, ROOM, SHARED_ROOM, WHOLE_UNIT, effective_availability, is_room_level,
)
from app.services.source_licence import DISPLAY, QUERY, evaluate_use


class InventoryKind(str, Enum):
    ROOM = "ROOM"
    BED_IN_SHARED_ROOM = "BED_IN_SHARED_ROOM"
    SHARED_UNIT = "SHARED_UNIT"
    WHOLE_PROPERTY = "WHOLE_PROPERTY"
    UNKNOWN = "UNKNOWN"


class RightsState(str, Enum):
    NOT_REVIEWED = "NOT_REVIEWED"
    ALLOWED = "ALLOWED"
    RESTRICTED = "RESTRICTED"
    DENIED = "DENIED"
    EXPIRED = "EXPIRED"


class PropertyState(str, Enum):
    UNREVIEWED = "UNREVIEWED"
    CORROBORATED = "CORROBORATED"
    FAILED = "FAILED"
    DISPUTED = "DISPUTED"


class AuthorityState(str, Enum):
    UNKNOWN = "UNKNOWN"
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    REVOKED = "REVOKED"
    FAILED = "FAILED"


class AvailabilityState(str, Enum):
    UNKNOWN = "UNKNOWN"
    SOURCE_ADVERTISED = "SOURCE_ADVERTISED"
    PROVIDER_CONFIRMED = "PROVIDER_CONFIRMED"
    UNAVAILABLE = "UNAVAILABLE"
    EXPIRED = "EXPIRED"
    CONFLICT = "CONFLICT"


class ContactState(str, Enum):
    MISSING = "MISSING"
    UNVALIDATED = "UNVALIDATED"
    VERIFIED_CHANNEL = "VERIFIED_CHANNEL"
    SUPPRESSED = "SUPPRESSED"


class DisplayState(str, Enum):
    INTERNAL_ONLY = "INTERNAL_ONLY"
    PUBLIC_UNVERIFIED = "PUBLIC_UNVERIFIED"
    VERIFIED_PARTNER = "VERIFIED_PARTNER"
    SUPPRESSED = "SUPPRESSED"


_KIND = {
    ROOM: InventoryKind.ROOM,
    BED_SPACE: InventoryKind.BED_IN_SHARED_ROOM,
    SHARED_ROOM: InventoryKind.SHARED_UNIT,
    WHOLE_UNIT: InventoryKind.WHOLE_PROPERTY,
}


def inventory_kind(scope: str | None) -> InventoryKind:
    return _KIND.get(str(scope or "").upper(), InventoryKind.UNKNOWN)


def rights_state(rule: Any, now: datetime) -> RightsState:
    """Unknown = denied. No registry row at all is NOT_REVIEWED."""
    if not rule:
        return RightsState.NOT_REVIEWED
    blockers = set(evaluate_use(rule, purpose=QUERY, now=now)) | set(evaluate_use(rule, purpose=DISPLAY, now=now))
    if not blockers:
        return RightsState.ALLOWED
    if "LICENCE_EXPIRED" in blockers:
        return RightsState.EXPIRED
    if blockers & {"KILL_SWITCH", "SOURCE_NOT_ACTIVE", "QUERY_NOT_ALLOWED", "UNSUPPORTED_ADAPTER_KIND"}:
        return RightsState.DENIED
    return RightsState.RESTRICTED


def describe(opp: Any, rule: Any, now: datetime | None = None, *, location_state: str | None = None) -> dict[str, Any]:
    """The SS10.3 candidate view. Explicit about every missing or unknown claim; ``bookable`` is always False."""
    now = now or datetime.now(timezone.utc)
    kind = inventory_kind(getattr(opp, "inventory_scope", None))
    rights = rights_state(rule, now)
    verification = str(getattr(opp, "verification_status", "") or "")
    blocked = getattr(opp, "status", None) == "BLOCKED"

    # ZR-EXT-DQ-001 SS4.1: the property is corroborated by location evidence (an exact geocode AND a provider-linked
    # proof), or by an explicit VERIFIED_PROPERTY decision. A verified provider does NOT make the property verified.
    if location_state == "DISPUTED":
        prop = PropertyState.DISPUTED
    elif location_state == "FAILED":
        prop = PropertyState.FAILED
    elif location_state == "CORROBORATED" or verification == "VERIFIED_PROPERTY":
        prop = PropertyState.CORROBORATED
    else:
        prop = PropertyState.UNREVIEWED
    if verification == "VERIFIED_AUTHORITY":
        authority = AuthorityState.VERIFIED
    elif verification == "VERIFICATION_IN_PROGRESS":
        authority = AuthorityState.PENDING
    else:
        authority = AuthorityState.UNKNOWN

    confirmed = effective_availability(
        getattr(opp, "room_availability", None),
        getattr(opp, "availability_confirmed_at", None),
        settings.external_availability_confirmation_ttl_seconds,
        now,
    )
    listing_status = str(getattr(opp, "listing_status", "") or "").upper()
    if listing_status == "INACTIVE" or confirmed == "UNAVAILABLE":
        availability = AvailabilityState.UNAVAILABLE
    elif confirmed == "EXPIRED":
        availability = AvailabilityState.EXPIRED
    elif confirmed == "VERIFIED_AVAILABLE":
        availability = AvailabilityState.PROVIDER_CONFIRMED
    elif listing_status == "ACTIVE":
        availability = AvailabilityState.SOURCE_ADVERTISED  # advertised only; never room availability
    else:
        availability = AvailabilityState.UNKNOWN

    if blocked:
        contact = ContactState.SUPPRESSED
    elif getattr(opp, "provider_contact_encrypted", None):
        contact = ContactState.UNVALIDATED  # a channel exists; nobody has proven it reaches the authorised person
    else:
        contact = ContactState.MISSING

    source_id = str(getattr(opp, "source_id", "") or "")
    cards_off = source_id == "rentcast" and not settings.rentcast_public_external_cards_enabled
    # ZR-EXT-DQ-001 T40: a demo source or hand-typed listings are test data, never labelled production inventory.
    test_data = source_id == "demo" or (source_id == "rentcast" and settings.rentcast_manual_mode)
    room_level = is_room_level(getattr(opp, "inventory_scope", None))

    reasons: list[str] = []
    if not room_level:
        reasons.append("NO_ROOM_UNIT_EVIDENCE")
    if authority is not AuthorityState.VERIFIED:
        reasons.append("NO_PROVIDER_AUTHORITY")
    if prop is not PropertyState.CORROBORATED:
        reasons.append("NO_PROPERTY_EVIDENCE")
    if contact is ContactState.MISSING:
        reasons.append("NO_CONTACT_CHANNEL")
    if availability is not AvailabilityState.PROVIDER_CONFIRMED:
        reasons.append("AVAILABILITY_NOT_CONFIRMED")
    if rights is not RightsState.ALLOWED:
        reasons.append(f"SOURCE_RIGHTS_{rights.value}")
    if cards_off:
        reasons.append("PUBLIC_CARDS_DISABLED")
    if test_data:
        reasons.append("TEST_DATASET")
    if blocked:
        reasons.append("SUPPRESSED")

    if blocked or rights in (RightsState.DENIED, RightsState.EXPIRED) or availability is AvailabilityState.UNAVAILABLE:
        display = DisplayState.SUPPRESSED
    elif cards_off or test_data or rights is not RightsState.ALLOWED or not room_level:
        display = DisplayState.INTERNAL_ONLY
    elif authority is AuthorityState.VERIFIED and prop is PropertyState.CORROBORATED:
        display = DisplayState.VERIFIED_PARTNER
    else:
        display = DisplayState.PUBLIC_UNVERIFIED

    seen = getattr(opp, "source_last_seen_at", None)
    return {
        "candidateId": getattr(opp, "external_opportunity_id", None),
        "origin": "TEST_DATASET" if test_data else "EXTERNAL_LICENSED_SOURCE",
        "source": source_id.upper(),
        "inventoryKind": kind.value,
        "sourceAdvertisedStatus": listing_status or "UNKNOWN",
        "rights": rights.value,
        "propertyEvidence": prop.value,
        "locationState": location_state or "UNREVIEWED",
        "authorityEvidence": authority.value,
        "contactability": contact.value,
        "availability": availability.value,
        "displayState": display.value,
        "publicDisplayPermitted": display in (DisplayState.PUBLIC_UNVERIFIED, DisplayState.VERIFIED_PARTNER),
        "bookable": False,
        "reasonCodes": reasons,
        "sourceLastSeenAt": seen.isoformat() if seen else None,
    }
