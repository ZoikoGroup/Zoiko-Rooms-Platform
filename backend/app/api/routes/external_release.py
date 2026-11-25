"""External introduction release API (ZR-SEARCH-003 SS11).

* ``POST /api/public/external-release/webhooks/agreements`` -- signed e-sign callback.
* ``/api/users/external-release/cases/{id}/...`` -- the renter grants/revokes a
  specific permission and asks for the release (their own cases only).
* ``POST /api/public/external-release/redeem`` -- the provider consumes the
  one-time token and receives only the fields the renter allowed.

No fees, rent or payment handling lives here.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.correlation import get_correlation_id
from app.db.session import get_db
from app.models.external_release import (
    ExternalConversionCase, ProviderAgreement, RenterDisclosurePermission,
)
from app.models.external_search import ExternalOpportunity, ProviderSuppression
from app.models.user_account import UserAccount
from app.services import agreement_signing
from app.services.agreement_signing import SigningDenied
from app.services.external_events import emit
from app.services.release_delivery import NO_APPROVED_CHANNEL, DeliveryFailed, deliver_release_token
from app.services.search_orchestrator import persist_external_cards
from app.services.website_card_handle import HandleInvalid, open_handle
from app.services.external_case_sync import sync_case
from app.services.esign_webhook import WebhookRejected, apply_event, verify_signature
from app.services.external_conversion import can_transition, transition
from app.services.introduction_release import ReleaseDenied, redeem_token, release_introduction
from app.services.market_legal_pack import contact_release_allowed
from app.services.public_rate_limit import check_public_rate_limit
from app.services.source_rights_registry import registry

public_router = APIRouter(prefix="/api/public/external-release", tags=["external-release"])
user_router = APIRouter(
    prefix="/api/users/external-release", tags=["user-external-release"],
    dependencies=[Depends(get_current_user)],
)

# The only renter fields that can ever be offered for disclosure.
PERMITTABLE_FIELDS = ("name", "email", "phone", "message")
VERIFIED_PROVIDER = "VERIFIED_AUTHORITY"
# ZR-EXT-006 / ZR-EXT-005 customer copy (Appendix D).
COPY = {
    "denied": "Your information remains private. The introduction could not be released.",
    "permission_needed": "Your permission is required before we introduce you to this provider.",
}


def _advance(case: ExternalConversionCase, *targets: str) -> None:
    for t in targets:
        if case.state == t:
            continue
        case.state = transition(case.state, t)
        case.state_history = [*(case.state_history or []),
                              {"to": t, "at": datetime.now(timezone.utc).isoformat()}]


def _own_case(db: Session, case_id: int, user: UserAccount) -> tuple[ExternalConversionCase, ExternalOpportunity]:
    case = db.get(ExternalConversionCase, case_id)
    opp = db.get(ExternalOpportunity, case.opportunity_id) if case else None
    if case is None or opp is None or opp.discovered_by_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")  # never reveal other users' cases
    return case, opp


# --- e-sign callback --------------------------------------------------------


@public_router.post("/webhooks/agreements")
async def agreement_webhook(
    request: Request, db: Session = Depends(get_db),
) -> dict[str, str]:
    body = await request.body()
    try:
        verify_signature(request.headers.get("x-zoiko-signature"), body)
        outcome = apply_event(db, body)
    except WebhookRejected as exc:
        db.rollback()
        emit(db, "agreement_webhook_rejected", trace_id=get_correlation_id(request), market=None,
             actor="system", resource_type="agreement", resource_id="-", detail=f"reason={exc.reason}")
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, exc.reason)
    if outcome == "applied":  # a replay changes nothing, so it is not logged as a new event
        completed = json.loads(body).get("status", "").lower() == "completed"
        emit(db, "agreement_executed" if completed else "invitation_declined",
             trace_id=get_correlation_id(request), market=None, actor="system",
             resource_type="agreement", resource_id="-", detail="source=esign_callback")
    db.commit()
    return {"status": "accepted", "result": outcome}


# --- claim a website card ---------------------------------------------------


class ClaimCardBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handle: str = Field(..., min_length=20, max_length=20000)


@user_router.post("/claim-card")
def claim_card(
    payload: ClaimCardBody, request: Request,
    db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user),
) -> dict:
    """Turn a card the signed-in renter saw on the public website into an
    opportunity they own, ready for the consent-gated contact request
    (``POST /api/users/external-search/opportunities/{id}/contact``).

    Nothing is contacted here and nothing is shared: this only records the lead
    for this renter. Claiming the same card twice returns the same opportunity.
    """
    try:
        card, cand, shared_opp_id = open_handle(payload.handle)
    except HandleInvalid:
        raise HTTPException(status.HTTP_410_GONE, "This search result has expired. Please search again.")

    opp: ExternalOpportunity | None = None
    private = None
    if shared_opp_id is not None:
        opp = db.get(ExternalOpportunity, shared_opp_id)
        if opp is None:
            raise HTTPException(status.HTTP_410_GONE, "This search result has expired. Please search again.")
        private = opp
    elif cand is not None:
        opp = (db.query(ExternalOpportunity)
               .filter_by(discovered_by_user_id=user.id, dedupe_hash=cand.dedupe_hash).first())
        private = cand

    if opp is None:
        saved = persist_external_cards(db, [card], user.id, private=[private])
        opp = db.get(ExternalOpportunity, saved[0].opportunity_id)
    emit(db, "external_candidate_found", trace_id=get_correlation_id(request), market=opp.market_code,
         actor="renter", resource_type="external_opportunity", resource_id=str(opp.id),
         detail=f"source={opp.source_id};channel=website_claim")
    db.commit()
    return {"opportunity_id": opp.id, "external_opportunity_id": opp.external_opportunity_id}


# --- case status ------------------------------------------------------------


class CaseOpenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opportunity_id: int = Field(..., ge=1)


def _case_view(case: ExternalConversionCase) -> dict:
    return {"case_id": case.id, "state": case.state, "market": case.market_code}


@user_router.post("/cases")
def open_case(
    payload: CaseOpenBody, db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user),
) -> dict:
    """Open (or fetch) the conversion case for one of the caller's own
    opportunities and bring it up to date with the evidence on file."""
    opp = db.get(ExternalOpportunity, payload.opportunity_id)
    if opp is None or opp.discovered_by_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    case = sync_case(db, opp)
    db.commit()
    return _case_view(case)


@user_router.get("/cases/{case_id}")
def case_status(
    case_id: int, db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user),
) -> dict:
    case, opp = _own_case(db, case_id, user)
    sync_case(db, opp, case)
    db.commit()
    return _case_view(case)


# --- provider signs the agreement (in-house e-signature) --------------------

_SIGN_STATUS = {
    "LINK_INVALID": (status.HTTP_403_FORBIDDEN, "This signing link is not valid."),
    "LINK_EXPIRED": (status.HTTP_410_GONE, "This signing link has expired. Ask Zoiko Rooms to send a new one."),
    "ALREADY_SIGNED": (status.HTTP_409_CONFLICT, "This agreement has already been signed."),
    "NOT_SIGNABLE": (status.HTTP_409_CONFLICT, "This agreement can no longer be signed."),
    "ACCEPTANCE_REQUIRED": (status.HTTP_422_UNPROCESSABLE_CONTENT, "Please confirm that you accept the agreement."),
    "FULL_NAME_REQUIRED": (status.HTTP_422_UNPROCESSABLE_CONTENT, "Please type your full legal name."),
    "DOCUMENT_CHANGED": (status.HTTP_409_CONFLICT, "The agreement changed since you opened it. Please reload and read it again."),
}


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    return (forwarded.split(",")[0].strip() if forwarded else "") or (request.client.host if request.client else "")


def _sign_guard(db: Session, token: str) -> None:
    allowed = check_public_rate_limit(
        db, principal=f"agreement:{token[-24:]}", limit=settings.public_room_search_rate_limit_max,
        window_seconds=settings.public_room_search_rate_limit_window_seconds,
    )
    db.commit()
    if not allowed:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Please wait a moment.")


def _signing_error(exc: SigningDenied) -> HTTPException:
    code, message = _SIGN_STATUS.get(exc.code, (status.HTTP_403_FORBIDDEN, "This signing link is not valid."))
    return HTTPException(code, message)


class AgreementTokenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(..., min_length=20, max_length=400)


class AgreementSignBody(AgreementTokenBody):
    typed_name: str = Field(..., min_length=1, max_length=200)
    accepted: bool
    document_hash: str = Field(..., min_length=64, max_length=64)


@public_router.post("/agreement/view")
def agreement_view(payload: AgreementTokenBody, db: Session = Depends(get_db)) -> dict:
    """The exact agreement text the provider will sign (an immutable snapshot)."""
    _sign_guard(db, payload.token)
    try:
        return agreement_signing.view(db, payload.token)
    except SigningDenied as exc:
        raise _signing_error(exc)


@public_router.post("/agreement/sign")
def agreement_sign(payload: AgreementSignBody, request: Request, db: Session = Depends(get_db)) -> dict:
    _sign_guard(db, payload.token)
    try:
        agreement = agreement_signing.sign(
            db, payload.token, typed_name=payload.typed_name, accepted=payload.accepted,
            document_hash=payload.document_hash, ip=_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
        )
    except SigningDenied as exc:
        db.rollback()
        raise _signing_error(exc)
    emit(db, "agreement_executed", trace_id=get_correlation_id(request), market=agreement.market_code,
         actor="provider", resource_type="agreement", resource_id=str(agreement.id), detail="source=internal_esign")
    db.commit()
    return {"signed": True}


@public_router.post("/agreement/decline")
def agreement_decline(payload: AgreementTokenBody, request: Request, db: Session = Depends(get_db)) -> dict:
    _sign_guard(db, payload.token)
    try:
        agreement_signing.decline(db, payload.token)
    except SigningDenied as exc:
        db.rollback()
        raise _signing_error(exc)
    emit(db, "invitation_declined", trace_id=get_correlation_id(request), market=None, actor="provider",
         resource_type="agreement", resource_id="-", detail="source=internal_esign")
    db.commit()
    return {"declined": True}


# --- renter permission ------------------------------------------------------


class PermissionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_ref: str = Field(..., min_length=1, max_length=120)
    purpose: str = Field(default="introduction", max_length=80)
    field_set: list[str] = Field(..., min_length=1, max_length=len(PERMITTABLE_FIELDS))
    expires_in_days: int = Field(default=14, ge=1, le=90)


@user_router.post("/cases/{case_id}/permissions", status_code=201)
def grant_permission(
    case_id: int, payload: PermissionBody, request: Request,
    db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user),
) -> dict:
    case, opp = _own_case(db, case_id, user)
    sync_case(db, opp, case)
    bad = [f for f in payload.field_set if f not in PERMITTABLE_FIELDS]
    if bad:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Field not shareable: {bad[0]}")
    if case.state not in ("PROVIDER_VERIFIED", "RENTER_PERMISSION_REQUESTED"):
        # Permission is only requested once the provider is verified (SS8).
        raise HTTPException(status.HTTP_409_CONFLICT, COPY["denied"])
    perm = RenterDisclosurePermission(
        case_id=case.id, renter_user_id=user.id, provider_ref=payload.provider_ref,
        purpose=payload.purpose, field_set=sorted(set(payload.field_set)),
        expires_at=datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days),
    )
    db.add(perm)
    agreement = (db.query(ProviderAgreement)
                 .filter_by(case_id=case.id, provider_ref=payload.provider_ref, status="EXECUTED").first())
    _advance(case, "RENTER_PERMISSION_REQUESTED", "RENTER_PERMISSION_GRANTED")
    if agreement and agreement.signature_verified:
        _advance(case, "INTRODUCTION_AUTHORIZED")
    emit(db, "renter_permission_granted", trace_id=get_correlation_id(request), market=case.market_code,
         actor="renter", resource_type="case", resource_id=str(case.id), detail=f"fields={perm.field_set}")
    db.commit()
    return {"permission_id": perm.id, "case_state": case.state, "fields": perm.field_set}


@user_router.post("/cases/{case_id}/permissions/{permission_id}/revoke")
def revoke_permission(
    case_id: int, permission_id: int, request: Request,
    db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user),
) -> dict:
    case, _ = _own_case(db, case_id, user)
    perm = db.get(RenterDisclosurePermission, permission_id)
    if perm is None or perm.case_id != case.id or perm.renter_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    if perm.revoked_at is None:
        perm.revoked_at = datetime.now(timezone.utc)
        if can_transition(case.state, "CONSENT_REFUSED") and case.state != "INTRODUCTION_RELEASED":
            _advance(case, "CONSENT_REFUSED")
        emit(db, "renter_permission_revoked", trace_id=get_correlation_id(request), market=case.market_code,
             actor="renter", resource_type="case", resource_id=str(case.id), detail="renter_withdrew")
    db.commit()
    return {"revoked": True, "case_state": case.state}


# --- release ----------------------------------------------------------------


class ReleaseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    permission_id: int
    agreement_id: int
    fields: list[str] = Field(..., min_length=1, max_length=len(PERMITTABLE_FIELDS))


@user_router.post("/cases/{case_id}/release")
def release(
    case_id: int, payload: ReleaseBody, request: Request,
    db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user),
) -> dict:
    case, opp = _own_case(db, case_id, user)
    sync_case(db, opp, case)  # a takedown, decline or suppression ends the case before release
    perm = db.get(RenterDisclosurePermission, payload.permission_id)
    agreement = db.get(ProviderAgreement, payload.agreement_id)
    if perm is None or agreement is None or perm.renter_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    suppressed = db.query(ProviderSuppression).filter_by(source_id=opp.source_id).first() is not None
    # The release and the delivery succeed or fail together: the token goes to the
    # provider's own contact (never back to the renter), and if it cannot be
    # delivered nothing was released. A savepoint undoes only this step.
    try:
        with db.begin_nested():
            result = release_introduction(
                db, case=case, permission=perm, agreement=agreement, requested_fields=payload.fields,
                market_approved=contact_release_allowed(db, case.market_code or opp.market_code),
                source_rights_valid=registry.is_fallback_allowed(opp.source_id),
                provider_verified_for_property=opp.verification_status == VERIFIED_PROVIDER,
                suppressed_or_revoked=suppressed,
                provider_suspended=opp.status == "BLOCKED",
            )
            deliver_release_token(opp, agreement, result.token)
    except ReleaseDenied as exc:
        emit(db, "introduction_release_denied", trace_id=get_correlation_id(request), market=case.market_code,
             actor="renter", resource_type="case", resource_id=str(case.id), detail=f"gates={','.join(exc.reasons)}")
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, {"message": COPY["denied"], "reasons": exc.reasons})
    except DeliveryFailed:
        emit(db, "introduction_delivery_failed", trace_id=get_correlation_id(request), market=case.market_code,
             actor="system", resource_type="case", resource_id=str(case.id), detail="no_approved_channel")
        db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, NO_APPROVED_CHANNEL)
    emit(db, "introduction_released", trace_id=get_correlation_id(request), market=case.market_code,
         actor="renter", resource_type="case", resource_id=str(case.id),
         detail=f"release={result.release_id};fields={result.fields_disclosed}")
    db.commit()
    return {"release_id": result.release_id, "fields_disclosed": result.fields_disclosed,
            "expires_at": result.expires_at.isoformat(), "delivered_to": "provider"}


# --- provider redeem --------------------------------------------------------


class RedeemBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(..., min_length=20, max_length=200)
    provider_ref: str = Field(..., min_length=1, max_length=120)


@public_router.post("/redeem")
def redeem(payload: RedeemBody, request: Request, db: Session = Depends(get_db)) -> dict:
    allowed = check_public_rate_limit(
        db, principal=f"release:{payload.token[-24:]}", limit=settings.public_room_search_rate_limit_max,
        window_seconds=settings.public_room_search_rate_limit_window_seconds,
    )
    db.commit()
    if not allowed:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Please wait a moment.")
    try:
        row = redeem_token(db, payload.token, recipient=payload.provider_ref)
    except ReleaseDenied as exc:
        emit(db, "introduction_redeem_denied", trace_id=get_correlation_id(request), market=None,
             actor="provider", resource_type="release", resource_id="-", detail=f"gates={','.join(exc.reasons)}")
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This introduction link is not valid.")
    perm = db.get(RenterDisclosurePermission, row.permission_id)
    renter = db.get(UserAccount, perm.renter_user_id)
    values = {"name": renter.full_name, "email": renter.email, "phone": renter.phone or ""}
    emit(db, "introduction_redeemed", trace_id=get_correlation_id(request), market=None,
         actor="provider", resource_type="release", resource_id=str(row.id), detail=f"fields={row.allowed_fields}")
    db.commit()
    return {"fields": {f: values[f] for f in row.allowed_fields if f in values}}
