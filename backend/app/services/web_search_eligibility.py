"""Website-only authority re-check on internal results (ZR-SEARCH-003 SS5.2, T05).

Publication already requires verified listing authority. This catches the gap
after publication: a room whose authority *was* verified and has since been
revoked, failed or expired must stop qualifying. Listings with no authority
record at all (legacy rows) are left alone, so this never hides inventory that
was never gated this way.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.authority_verification import AuthorityVerification
from app.models.listing import Listing
from app.models.room import Room
from app.services.authority_service import valid_for_room


def authority_defect_listing_ids(db: Session, listing_ids: list[str]) -> set[str]:
    """Listings with a room whose authority was once recorded but is not
    currently valid (never an error: a lookup failure leaves the listing in)."""
    if not listing_ids:
        return set()
    defects: set[str] = set()
    for listing in db.query(Listing).filter(Listing.id.in_(listing_ids)).all():
        if not listing.room_id:
            continue
        room = db.get(Room, listing.room_id)
        if room is None:
            continue
        ever_recorded = (
            db.query(AuthorityVerification.id)
            .filter(AuthorityVerification.property_id == room.property_id)
            .first() is not None
        )
        if ever_recorded and valid_for_room(db, listing.room_id) is None:
            defects.add(listing.id)
    return defects
