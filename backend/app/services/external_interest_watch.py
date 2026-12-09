"""Tell the customers who showed interest in an external room what happens to it after Zoiko Rooms invites its provider.

Three moments, each one notice per customer (in the app, and by email to their account address):

1. the provider answers the invitation ("I would like to list this room");
2. the provider signs in and creates a DRAFT listing from the invitation (the "claim link");
3. that listing is published and is live on Zoiko Rooms.

Only customers who have an account are told. A visitor who left details but never signed up is not emailed: their details
are kept only to continue their request once they create an account, and they are wiped after 7 days.

A customer is told nothing about the provider: no name, contact, address or owner. The notice says what happened to the
room, never who answered.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_search import ExternalListingInvitation, ExternalOpportunity
from app.models.user_account import UserAccount
from app.services import external_owner_lookup as owners

logger = logging.getLogger(__name__)

NOTICE_TYPE = "external_search.update"


def customers_for_room(db: Session, source_id: str, room_key: str) -> list[UserAccount]:
    """The active accounts that clicked Interested on this room. The room is matched by the same key the admin page and
    the website use (built from the room's own stable hash), so every customer who asked about it is found."""
    if not room_key:
        return []
    stmt = select(ExternalOpportunity).where(
        ExternalOpportunity.source_id == source_id, ExternalOpportunity.discovered_by_user_id.isnot(None),
    )
    if room_key.startswith("room:"):
        stmt = stmt.where(ExternalOpportunity.dedupe_hash.startswith(room_key[len("room:"):]))
    elif room_key.startswith("opp:") and room_key[4:].isdigit():
        stmt = stmt.where(ExternalOpportunity.id == int(room_key[4:]))
    else:
        return []
    users: dict[int, UserAccount] = {}
    for opp in db.scalars(stmt).all():
        if owners.room_key(opp.dedupe_hash, f"opp:{opp.id}") != room_key:
            continue  # a hash that only starts the same way
        user = db.get(UserAccount, opp.discovered_by_user_id)
        if user is not None and user.is_active:
            users[user.id] = user
    return list(users.values())


def _tell(db: Session, users: list[UserAccount], *, title: str, message: str, link: str, entity_id: str) -> int:
    """One in-app notice and one email per customer. ``entity_id`` must differ for each moment ("<id>:replied", ":claimed",
    ":live"): the notification table refuses a second notice with the same type, entity and recipient. Each is best effort: a failure for one customer never stops the
    others, and never breaks the provider's request or the publishing of a listing."""
    from app.core.mailer import send_email
    from app.crud.notification import notify_user

    told = 0
    for user in users:
        try:
            notify_user(
                db, user.id, title=title, message=message, notification_type=NOTICE_TYPE,
                related_entity_type="external_listing_invitation", related_entity_id=entity_id,
            )
            if user.email:
                send_email(user.email, title, heading=title, body_lines=[message], cta_label="Open Zoiko Rooms", cta_url=link)
            told += 1
        except Exception:  # noqa: BLE001
            logger.exception("external interest notice: could not tell user %s", user.id)
    return told


def _area(inv: ExternalListingInvitation) -> str:
    return (inv.area or "").strip() or "the area you searched"


def on_provider_responded(db: Session, inv: ExternalListingInvitation, *, now: datetime | None = None) -> bool:
    """The provider said they would like to list the room. Records it once and tells the interested customers.
    Returns True the first time, False when it was already recorded (a repeat click changes nothing)."""
    if inv.responded_at is not None or inv.opted_out_at is not None:
        return False
    inv.responded_at = now or datetime.now(timezone.utc)
    db.flush()
    users = customers_for_room(db, inv.source_id, inv.external_id)
    _tell(
        db, users, title="Good news about a room you were interested in",
        message=(
            f"The provider of a room in {_area(inv)} that you were interested in has replied to Zoiko Rooms and would like "
            "to list it. Nothing is confirmed yet: the room has to pass our checks before it is published. "
            "We will tell you as soon as it is live."
        ),
        link=f"{settings.email_site_url}/find-a-room", entity_id=f"{inv.id}:replied",
    )
    return True


class InvitationNotClaimable(Exception):
    pass


def claim_listing(db: Session, inv: ExternalListingInvitation, user: UserAccount) -> Any:
    """The provider, signed in, creates a DRAFT listing from the invitation. It starts empty apart from the non-identifying
    words of the invitation (area, type, rent): the host adds the real details, photos and checks, and the usual
    identity, property and authority checks and the Listing Fee apply before anything is published."""
    from app.crud.ids import new_id
    from app.crud.listing import _unique_slug
    from app.models.listing import Listing

    if inv.opted_out_at is not None:
        raise InvitationNotClaimable("This invitation was opted out of, so it cannot be used.")
    if not getattr(user, "party_id", None):
        raise InvitationNotClaimable("Your account needs a host profile before you can list a room.")
    if inv.listing_id:
        existing = db.get(Listing, inv.listing_id)
        if existing is not None:
            if existing.party_id != user.party_id:
                raise InvitationNotClaimable("This room has already been claimed.")
            return existing
    city = _area(inv)
    name = f"Room in {city}"[:255]
    listing = Listing(
        id=new_id("L"), slug=_unique_slug(db, name), name=name, property_type="private_room",
        room_type=(inv.room_type or "private_room")[:255], city=city[:255], location=city[:500],
        latitude=None, longitude=None, price_per_night=0, currency="USD", rating=0.0, review_count=0,
        guests=1, bedrooms=1, bathrooms=1, min_stay_nights=30,
        description="Started from a Zoiko Rooms invitation. Add your own description, photos and checks to publish.",
        state="DRAFT", tags=["external-claimed"], party_id=user.party_id,
    )
    db.add(listing)
    db.flush()
    if inv.responded_at is None:
        inv.responded_at = datetime.now(timezone.utc)
    inv.listing_id = listing.id
    db.flush()
    users = customers_for_room(db, inv.source_id, inv.external_id)
    _tell(
        db, users, title="The room you were interested in is being listed",
        message=(
            f"The provider of a room in {_area(inv)} has started listing it on Zoiko Rooms. It will appear once it has "
            "passed our identity, property and authority checks. We will tell you the moment it is live."
        ),
        link=f"{settings.email_site_url}/find-a-room", entity_id=f"{inv.id}:claimed",
    )
    return listing


def on_listing_live(db: Session, listing: Any, *, now: datetime | None = None) -> int:
    """A listing was just published. If it was created from an invitation, tell each interested customer, once.
    Never raises: publishing must not depend on a notice."""
    try:
        invs = db.scalars(
            select(ExternalListingInvitation).where(
                ExternalListingInvitation.listing_id == listing.id, ExternalListingInvitation.live_notified_at.is_(None),
            )
        ).all()
        total = 0
        for inv in invs:
            users = customers_for_room(db, inv.source_id, inv.external_id)
            city = (getattr(listing, "city", "") or _area(inv)).strip()
            total += _tell(
                db, users, title="A room you were interested in is now live",
                message=(
                    f"Good news: a room in {city} that you were interested in is now listed on Zoiko Rooms. "
                    "Open it to see the details and ask to apply."
                ),
                link=f"{settings.email_site_url}/find-a-room?city={city}", entity_id=f"{inv.id}:live",
            )
            inv.live_notified_at = now or datetime.now(timezone.utc)
        if invs:
            db.commit()
        return total
    except Exception:  # noqa: BLE001
        logger.exception("external interest notice: live notice failed for listing %s", getattr(listing, "id", "?"))
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return 0
