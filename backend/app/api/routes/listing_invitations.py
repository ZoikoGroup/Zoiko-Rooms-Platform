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

from app.core.correlation import get_correlation_id
from app.db.session import get_db
from app.services import external_listing_invitation as invites

public_router = APIRouter(prefix="/api/public/listing-invitations", tags=["public-listing-invitations"])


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
