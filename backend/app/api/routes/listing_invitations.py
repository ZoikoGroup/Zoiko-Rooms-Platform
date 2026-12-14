"""The provider's own side of a "list your room on Zoiko Rooms" invitation (email or posted letter).

``/api/public/listing-invitations``: no account. A signed token from the invitation shows only the non-identifying room
words (area, type, rent) and lets the provider opt out of all contact. Sending the invitation is an admin action on an
interested customer's request (see ``external_interests_admin``); nothing here is reachable by a renter, and no owner or
address is ever shown.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.correlation import get_correlation_id
from app.db.session import get_db
from app.models.user_account import UserAccount
from app.services import external_interest_watch as watch
from app.services import external_listing_invitation as invites
from app.services.audit_ext import log_external_search_event

public_router = APIRouter(prefix="/api/public/listing-invitations", tags=["public-listing-invitations"])
user_router = APIRouter(prefix="/api/users/listing-invitations", tags=["user-listing-invitations"])


class _TokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=10, max_length=400)


@public_router.get("/view")
def view_invitation(token: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return invites.public_view(db, token)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None


@public_router.post("/opt-out")
def opt_out(payload: _TokenIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return invites.opt_out(db, payload.token, correlation_id=get_correlation_id(request))
    except PermissionError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None


@public_router.post("/respond")
def respond(payload: _TokenIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The provider says they would like to list the room. No account needed. Tells the customers who were interested
    (once); a repeat click changes nothing."""
    try:
        row = invites._row_for(db, payload.token)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    if row.opted_out_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "You opted out of contact from Zoiko Rooms, so this invitation is closed.")
    if watch.on_provider_responded(db, row):
        log_external_search_event(
            db, action="listing_invite.responded", resource_type="external_listing_invitation", resource_id=str(row.id),
            correlation_id=get_correlation_id(request), reason="provider",
        )
    db.commit()
    return invites.public_view(db, payload.token)


@user_router.post("/claim")
def claim(
    payload: _TokenIn, request: Request, db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user),
) -> dict[str, Any]:
    """The provider, signed in, creates a DRAFT listing from the invitation. Nothing is published by this."""
    try:
        row = invites._row_for(db, payload.token)
        listing = watch.claim_listing(db, row, user)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    except watch.InvitationNotClaimable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    log_external_search_event(
        db, action="listing_invite.claimed", resource_type="external_listing_invitation", resource_id=str(row.id),
        correlation_id=get_correlation_id(request), reason=f"listing:{listing.id};user:{user.id}",
    )
    db.commit()
    return {"listing_id": listing.id, "slug": listing.slug, "state": listing.state}
