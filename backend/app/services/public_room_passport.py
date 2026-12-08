"""Public Room Passport for a listed room (client app design, screen 7).

What renters may see about the checks behind a public room: which of the three
publication checks passed (identity, property, authority) and when, plus the kinds of
supporting evidence on file. It reuses the publish gate's own lookups
(crud/listing.py publication_gate_failures), so the passport can never claim more
than the gate accepted.

Never exposed: documents, names, addresses, document numbers, reviewer notes or
anything else from the evidence itself. Only booleans, dates and evidence kinds.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.crud.authority import get_valid_authority_for_room
from app.crud.identity_verification import get_verified_identity_for_party
from app.crud.property_verification import get_valid_property_verification_for_room
from app.models.listing import Listing


def _when(record, *fields: str) -> datetime | None:
    for f in fields:
        value = getattr(record, f, None)
        if value is not None:
            return value
    return None


_RELATIONSHIP_LABELS = {
    # models/authority_verification.py RELATIONSHIP_TYPES (+ the older AuthorityRecord ones)
    "OWNER": "the owner",
    "CO_OWNER": "a co-owner",
    "LEASEHOLD_OWNER": "the leasehold owner",
    "RESIDENT_OWNER": "the resident owner",
    "REPRESENTATIVE": "the owner's representative",
    "ESTATE_TRUSTEE": "the estate's trustee",
    "AGENT": "a letting agent",
    "PROPERTY_MANAGER": "the property manager",
    "MANAGER": "the property manager",
    "TENANT_SUBLETTER": "the tenant, subletting with permission",
    "MASTER_LESSEE": "the head tenant (master lessee)",
}


def build_public_passport(db: Session, listing: Listing) -> dict:
    room = listing.room
    if room is None or room.property is None:
        # A listing without a room behind it can't have passed the publish checks.
        identity = prop = authority = None
    else:
        identity = get_verified_identity_for_party(db, room.property.owner_party_id)
        prop = get_valid_property_verification_for_room(db, listing.room_id)
        authority = get_valid_authority_for_room(db, listing.room_id)

    checks = [
        {
            "key": "identity",
            "verified": identity is not None,
            "verifiedAt": _when(identity, "verified_at", "decided_at", "updated_at") if identity else None,
        },
        {
            "key": "property",
            "verified": prop is not None,
            "verifiedAt": _when(prop, "verified_at", "decided_at", "updated_at") if prop else None,
        },
        {
            "key": "authority",
            "verified": authority is not None,
            "verifiedAt": _when(authority, "verified_at", "decided_at", "effective_at", "created_at") if authority else None,
        },
    ]

    evidence: list[dict] = []
    if authority is not None:
        rel = (getattr(authority, "relationship_type", "") or "").upper()
        who = _RELATIONSHIP_LABELS.get(rel)
        evidence.append(
            {
                "key": "provider_declared",
                "at": _when(authority, "attested_at", "submitted_at", "created_at"),
                "detail": f"The provider declared they are {who} of this room." if who else "Information provided by the owner or agent.",
            }
        )
    if prop is not None:
        # Property-level location check (address and map pin) or an older per-room
        # document review: say which, without any of the details.
        if getattr(prop, "address_confirmed_at", None) is not None or getattr(prop, "address_status", ""):
            evidence.append(
                {
                    "key": "address_checked",
                    "at": _when(prop, "address_confirmed_at", "decided_at", "verified_at"),
                    "detail": "The address was checked and the location confirmed on the map.",
                }
            )
        if getattr(prop, "document_file_path", None):
            evidence.append(
                {
                    "key": "document_reviewed",
                    "at": _when(prop, "verified_at", "created_at"),
                    "detail": "An ownership or tenancy document was reviewed by Zoiko Rooms.",
                }
            )
        if getattr(prop, "state", "") == "VERIFIED" and not any(e["key"] == "address_checked" for e in evidence):
            evidence.append(
                {
                    "key": "address_checked",
                    "at": _when(prop, "decided_at", "verified_at"),
                    "detail": "The property was reviewed and approved by Zoiko Rooms.",
                }
            )

    return {"listingId": listing.id, "checks": checks, "evidence": evidence}
