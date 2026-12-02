"""A visitor's interest in an external room before they have an account (see ``services.external_interest``).

* ``POST /api/public/external-interest``: no account. Takes the room's handle, an email and a phone, and the
  visitor's acceptance of the notice. Rate-limited per visitor address. Nothing is sent to anyone.
* ``POST /api/users/external-interest/claim``: signed in. Links this person's saved interests to their account
  (with proof, see the service) and returns the rooms ready for the consent step.
"""

from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.correlation import get_correlation_id
from app.db.session import get_db
from app.models.user_account import UserAccount
from app.services import external_interest as interest
from app.services.public_rate_limit import check_public_rate_limit

public_router = APIRouter(prefix="/api/public/external-interest", tags=["external-interest"])
user_router = APIRouter(prefix="/api/users/external-interest", tags=["user-external-interest"])


class _CaptureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handle: str = Field(..., min_length=20, max_length=20000)
    email: str = Field(..., min_length=3, max_length=254)
    phone: str = Field(..., min_length=7, max_length=30)
    # The visitor has seen the notice. A request that does not say so is refused.
    notice_accepted: bool = False


def _visitor(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    ip = (forwarded.split(",")[0].strip() if forwarded else "") or (request.client.host if request.client else "unknown")
    return "interest:" + hashlib.sha256(ip.encode()).hexdigest()[:32]


@public_router.get("/notice")
def notice() -> dict:
    """The wording the form shows, and whether saving interest is switched on."""
    return {
        "enabled": settings.external_interest_capture_enabled,
        "version": interest.NOTICE_VERSION,
        "text": interest.NOTICE_TEXT.format(days=settings.external_interest_ttl_days),
    }


@public_router.post("")
def capture_interest(payload: _CaptureIn, request: Request, db: Session = Depends(get_db)) -> dict:
    if not settings.external_interest_capture_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not available.")
    if not payload.notice_accepted:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Please accept the notice to continue.")
    if not check_public_rate_limit(db, principal=_visitor(request), limit=settings.external_interest_rate_limit_max,
                                   window_seconds=3600):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Please try again later.")
    try:
        captured = interest.capture(db, handle=payload.handle, email=payload.email, phone=payload.phone)
    except interest.HandleInvalid:
        raise HTTPException(status.HTTP_410_GONE, "This search result has expired. Please search again.") from None
    except interest.InterestRejected as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from None
    db.commit()
    return {"secret": captured.secret, "expires_at": captured.expires_at.isoformat(), "notice_version": interest.NOTICE_VERSION}


class _ClaimIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    secrets: list[str] = Field(default_factory=list, max_length=20)


@user_router.post("/claim")
def claim_interest(
    payload: _ClaimIn, request: Request, db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user),
) -> dict:
    result = interest.claim_for_user(db, user, payload.secrets, trace_id=get_correlation_id(request))
    db.commit()
    return {"claimed": result.claimed, "awaiting_email_confirmation": result.awaiting_email_confirmation}
