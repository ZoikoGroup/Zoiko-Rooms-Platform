"""Admin: customers who showed interest in an external room, with the room and its owner, and the invitation to
the owner (see ``services.external_interest_admin``).

Everything here is admin-only. Opening an entry for the first time looks the owner up (one request to the source,
stored encrypted). Sending the invitation, by email to a contact the source gave or by a printed letter to the
owner's mailing address, is one explicit click after the admin has read it.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin
from app.core.correlation import get_correlation_id
from app.db.session import get_db
from app.models.admin_user import AdminUser
from app.services import contact_resolution
from app.services import external_interest_admin as svc
from app.services import external_listing_invitation as invites
from app.services.audit_ext import log_external_search_event

router = APIRouter(
    prefix="/api/admin/external-interests", tags=["admin-external-interests"], dependencies=[Depends(get_current_admin)]
)

_ROOM_KEYS = (
    "city", "country", "room_type", "bedrooms", "bathrooms", "square_feet", "year_built", "days_on_market",
    "advertised_price_minor", "currency", "price_period", "exact_address", "provider_name", "provider_contact",
    "source_url",
)


def _view(db: Session, interest: svc.Interest) -> dict[str, Any]:
    room = interest.room
    email = invites.eligibility(db, room)
    letter = svc.letter_eligibility(db, interest)
    last = invites.last_invitation(db, room.source_id, room.external_id)
    outcome = svc.outcome_for(db, interest)
    owner = svc.owner_state(db, interest)
    contact = contact_resolution.resolve(
        raw_contact=room.contact, email_eligible=email.ok, eligibility_reasons=email.reasons,
        owner_checked=bool(owner["checked"]), owner_record=owner["owner"] is not None,
    )
    return {
        "contact": contact,
        "room_key": room.external_id,
        "outcome": None if outcome is None else {
            "status": outcome.outcome, "decided_at": outcome.decided_at.isoformat(),
            "notified_at": outcome.notified_at.isoformat() if outcome.notified_at else None,
            "notify_status": outcome.notify_status,
        },
        "unreachable_blocked_reasons": svc.unreachable_blockers(db, interest),
        "key": interest.key,
        "stage": interest.stage,
        "created_at": interest.created_at.isoformat(),
        "outreach_status": interest.outreach_status,
        "customer": interest.customer,
        "consent": interest.consent,
        "room": {
            "source_id": room.source_id, **{k: room.get(k) for k in _ROOM_KEYS},
            "image_urls": [u for u in (room.get("image_urls") or []) if isinstance(u, str) and u.startswith("https://")][:6],
        },
        "owner": owner,
        "location": svc.location_verdict(db, interest),
        "availability": svc.availability_view(interest),
        "invitation": {"status": last.status, "sent_at": last.sent_at.isoformat()} if last else None,
        "email_invite": {"can_send": email.ok, "blocked_reasons": list(email.reasons), "to": room.contact if "@" in room.contact else None},
        "letter": {"can_prepare": not letter, "blocked_reasons": letter},
    }


def _interest_or_404(db: Session, key: str) -> svc.Interest:
    interest = svc.find_interest(db, key)
    if interest is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That interested customer is no longer stored (it may have expired).")
    return interest


@router.get("")
def list_interests(
    request: Request, limit: int = 100, admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = svc.load_interests(db, limit=max(1, min(limit, 200)))
    log_external_search_event(
        db, action="external_interests.admin_viewed", resource_type="external_interest", resource_id="list",
        correlation_id=get_correlation_id(request), reason=f"admin:{admin.id};entries={len(items)}",
    )
    db.commit()
    views = [_view(db, i) for i in items]
    return {
        "interests": views, "total": len(items), "owner_lookup": svc.lookup_info(),
        # ZR-EXT-OC-002 D02-02: unresolved rooms feed partner sourcing; counts only, ranked by interest.
        "sourcing": {"queue": contact_resolution.sourcing_queue(views), "coverage": contact_resolution.coverage(views)},
    }


class _ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: bool = False


@router.post("/{key}/owner-lookup")
def look_up_owner(
    key: str, payload: _ConfirmIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Look up the owner of this entry's room (one request unless already stored). Normal outcomes, such as "no
    owner on record" or "switched off", are answers (status 200), not errors."""
    if not payload.confirm:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Confirm that this uses one request from the monthly allowance.")
    interest = _interest_or_404(db, key)
    result = svc.look_up_owner(db, interest)
    log_external_search_event(
        db, action="owner_lookup.admin", resource_type="external_owner_record", resource_id=interest.room.external_id[:64],
        correlation_id=get_correlation_id(request), reason=f"admin:{admin.id};status={result.status}",
    )
    db.commit()
    return {
        "status": result.status, "request_made": result.request_made, "reasons": list(result.reasons),
        "owner": svc.owner_state(db, interest), "owner_lookup": svc.lookup_info(),
    }


@router.post("/{key}/location-check")
def check_location(
    key: str, payload: _ConfirmIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Is this room's location genuine? Runs the map check now (one map request) and says so in plain words."""
    if not payload.confirm:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Confirm that you want to run the map check (it uses one map request).")
    interest = _interest_or_404(db, key)
    result = svc.check_location(db, interest, actor=str(admin.email))
    log_external_search_event(
        db, action="external_interests.location_checked", resource_type="external_interest", resource_id=key,
        correlation_id=get_correlation_id(request), reason=f"admin:{admin.id};verdict={result['verdict']}",
    )
    db.commit()
    return {"location": result}


@router.post("/{key}/source-recheck")
def recheck_source(
    key: str, payload: _ConfirmIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Ask the source about this one room now (one request). It can only rule a room out; it never confirms one."""
    if not payload.confirm:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Confirm that you want to ask the source (it uses one request).")
    interest = _interest_or_404(db, key)
    result = svc.recheck_source(db, interest)
    log_external_search_event(
        db, action="external_interests.source_rechecked", resource_type="external_interest", resource_id=key,
        correlation_id=get_correlation_id(request), reason=f"admin:{admin.id};status={result['status']};request={result['request_made']}",
    )
    db.commit()
    return {"recheck": result, "owner_lookup": svc.lookup_info()}


class _EmailIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str


@router.put("/{key}/provider-email")
def edit_provider_email(
    key: str, payload: _EmailIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Correct the address the invitation goes to. Sends nothing; the contact rules still apply when it is sent."""
    interest = _interest_or_404(db, key)
    try:
        svc.set_provider_email(db, interest, payload.email)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    # the address itself is personal data: the audit trail records who changed it, never the address
    log_external_search_event(
        db, action="external_interests.provider_email_edited", resource_type="external_interest", resource_id=key,
        correlation_id=get_correlation_id(request), reason=f"admin:{admin.id}",
    )
    db.commit()
    return {"view": _view(db, _interest_or_404(db, key))}


@router.get("/{key}/invitation-preview")
def invitation_preview(key: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The email that would go to the room's listing contact. Sends nothing."""
    return invites.preview(db, _interest_or_404(db, key).room)


@router.post("/{key}/invite")
def send_email_invitation(
    key: str, payload: _ConfirmIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not payload.confirm:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Confirm that you have read the invitation before sending.")
    interest = _interest_or_404(db, key)
    try:
        row = invites.send(db, interest.room, admin_id=admin.id, correlation_id=get_correlation_id(request))
    except invites.InviteBlocked as exc:
        db.commit()  # keep the audit row that records the refusal
        raise HTTPException(status.HTTP_409_CONFLICT, "Not sent: " + "; ".join(exc.reasons)) from None
    if row.status != "SENT":
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The email could not be delivered. Nothing was recorded as sent.")
    return {"invitation_id": row.id, "status": row.status, "sent_at": row.sent_at.isoformat()}


@router.get("/{key}/owner-letter-preview")
def owner_letter_preview(key: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The letter that would be prepared for the owner, with placeholder links. Records nothing."""
    return svc.letter_preview(db, _interest_or_404(db, key))


@router.post("/{key}/owner-letter")
def prepare_owner_letter(
    key: str, payload: _ConfirmIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Prepare the owner's letter with their own link, and record it. Staff print and post it."""
    if not payload.confirm:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Confirm that you have read the letter before preparing it.")
    interest = _interest_or_404(db, key)
    try:
        return svc.prepare_letter(db, interest, admin_id=admin.id, correlation_id=get_correlation_id(request))
    except invites.InviteBlocked as exc:
        db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, "Not prepared: " + "; ".join(exc.reasons)) from None


@router.get("/{key}/unreachable-preview")
def unreachable_preview(key: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The message the customer would get if nobody can be reached about this room. Sends nothing."""
    return svc.unreachable_preview(db, _interest_or_404(db, key))


@router.post("/{key}/unreachable")
def mark_unreachable(
    key: str, payload: _ConfirmIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark the room "cannot be reached" and tell the customer, with ways forward. One explicit click after reading."""
    if not payload.confirm:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Confirm that you have read the message before sending it.")
    interest = _interest_or_404(db, key)
    try:
        return svc.mark_unreachable(db, interest, admin_id=admin.id, correlation_id=get_correlation_id(request))
    except invites.InviteBlocked as exc:
        db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, "Not sent: " + "; ".join(exc.reasons)) from None
    except svc.NotifyFailed as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
