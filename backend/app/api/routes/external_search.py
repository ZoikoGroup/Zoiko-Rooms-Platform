"""REST surface for the ZR-AI-SEARCH-001 external search protocol.

These need point at the same deterministic services the chat tools use
(``search_orchestrator`` / ``external_outreach``), so the UI and the assistant
agree on the search waterfall, rights gates and masked-card rules.

Auth: user routes are scoped to ``zoiko_user_token``; admin routes to
``zoiko_admin_token``. Source-registry listing additionally requires super admin
(mirroring the ``manage_source_registry`` chat tool).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone as _tz

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel as _BaseModel, ConfigDict as _ConfigDict, Field as _Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin, get_current_user, require_super_admin
from app.core.correlation import get_correlation_id
from app.core.rate_limit import external_search_limiter
from app.db.session import get_db
from app.models.admin_user import AdminUser
from app.models.external_search import ExternalOpportunity, ProviderOutreach, SourceRightRegistry
from app.models.user_account import UserAccount
from app.schemas.external_search import (
    ExternalCardResult,
    ExternalContactRestRequest,
    ExternalSearchRestRequest,
    ExternalSearchRestResponse,
    OutreachCreated,
    SourceRegistryUpsert,
    SearchState as SearchStateEnum,
)
from app.services.audit_ext import log_external_search_event
from app.services.external_outreach import outreach_service
from app.services.external_search_crypto import decrypt_contact
from app.services.feed_formats import FEED_FORMATS, FeedFormatError, parse_feed
from app.services.feed_sync import MAX_FEED_BYTES
from app.services.external_broker import validate_fetch_url
from app.services.partner_feeds import partner_feed_adapter
from app.services.source_rights_registry import registry
from app.services.search_orchestrator import SearchQuery, orchestrator, persist_external_cards

router = APIRouter(prefix="/api/users/external-search", tags=["user-external-search"], dependencies=[Depends(get_current_user)])
admin_router = APIRouter(prefix="/api/admin/external-search", tags=["admin-external-search"], dependencies=[Depends(get_current_admin)])

def _rate_limit_or_raise(
    request: Request,
    user_id: int | None = None,
    *,
    resource: str = "search",
) -> None:
    """Section 8 abuse controls: bulk/scraping-style throttling per actor."""
    if not external_search_limiter.allow(f"external_search:{resource}:{user_id or 'anonymous'}"):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Rate limit exceeded for external search. Try again shortly.",
        )


def _consent_record(message: str, consent_fields: list[str], lead_details: dict[str, str] | None = None) -> dict:
    """What the renter explicitly agreed to share (Section 7.4), recorded with
    the intro request before any outreach is dispatched. Detail values are
    kept only for consented fields; the message is scrubbed of contact data."""
    from app.services.anti_circumvention import sanitizer

    return {
        "basis": "user_requested_contact",
        "message": sanitizer.sanitize_text(message),
        "consent_fields": consent_fields,
        "lead_details": {k: v for k, v in (lead_details or {}).items() if k in consent_fields},
        "at": datetime.now(_tz.utc).isoformat(),
    }


@router.post("/search", response_model=ExternalSearchRestResponse)
def external_search(
    payload: ExternalSearchRestRequest,
    request: Request,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExternalSearchRestResponse:
    """Internal-first search waterfall with controlled external fallback."""
    import logging

    _rate_limit_or_raise(request, user.id, resource="search")
    logger = logging.getLogger("zoiko.external_search")
    correlation_id = get_correlation_id(request)
    query = SearchQuery(
        q=payload.q,
        city=payload.city,
        country=payload.country or payload.market_code,
        min_price=payload.min_price,
        max_price=payload.max_price,
        move_in_from=payload.move_in_from,
        move_in_to=payload.move_in_to,
        room_type=payload.room_type,
        objective_filters=payload.objective_filters,
        limit_internal=payload.limit_internal,
        limit_external=payload.limit_external,
        latitude=payload.latitude,
        longitude=payload.longitude,
        radius_m=payload.radius_m,
    )
    result = orchestrator.search(db, query, correlation_id=correlation_id, actor_id=user.id)
    disc = result.discovery
    logger.info(
        "user external-search q=%r city=%r state=%s internal=%d external=%d",
        payload.q, payload.city, disc.state.value, disc.internal_matches, len(disc.external_matches),
    )

    # Persist each discovered extra listing so the client can start a
    # consent-gated contact request with a real opportunity id. Discovery is a
    # platform record (ZR-AI-SEARCH-001 15.3), not just a rendered card.
    cards_out: list[ExternalCardResult] = []
    if disc.state == SearchStateEnum.EXTERNAL_DISCOVERED:
        cards_out = persist_external_cards(db, disc.external_matches, user.id, result.external_private)

    db.commit()
    return ExternalSearchRestResponse(
        query_id=disc.query_id,
        search_route=disc.search_route,
        external_search_status=disc.external_search_status,
        state=disc.state.value,
        internal_matches=disc.internal_matches,
        # Ranking internals (_relevance, _trust, ...) never leave the server.
        internal_results=[
            {k: v for k, v in row.items() if not k.startswith("_")} for row in result.internal_results
        ],
        external_matches=cards_out,
        fallback_triggered=disc.fallback_triggered,
        consent_required=disc.consent_required,
        disclosure_text=disc.disclosure_text,
        guardrail_notes=disc.guardrail_notes,
        audit_id=disc.audit_id,
    )


@router.post("/opportunities/{opportunity_id}/contact", response_model=OutreachCreated)
def request_provider_contact(
    opportunity_id: int,
    payload: ExternalContactRestRequest,
    request: Request,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OutreachCreated:
    """Record a user's request for Zoiko Rooms to contact an external provider.

    Runs Section 9 step 1 (INTRO_REQUESTED) and step 2 (eligibility, channel
    from the source's rights) via ``request_intro``. Fails closed: unknown,
    BLOCKED or rights-less opportunities are rejected, and only the user whose
    search discovered the opportunity can request it.
    """
    _rate_limit_or_raise(request, user.id, resource="contact")

    po_record: ProviderOutreach
    try:
        po_record = outreach_service.request_intro(
            db,
            user_id=user.id,
            opportunity_id=opportunity_id,
            consent_fields=_consent_record(payload.message, payload.consent_fields, payload.lead_details),
            correlation_id=get_correlation_id(request),
        )
    except PermissionError as exc:
        log_external_search_event(
            db,
            action="outreach.blocked.rights",
            resource_type="external_opportunity",
            resource_id=str(opportunity_id),
            correlation_id=get_correlation_id(request),
            reason=f"user:{user.id} {exc}",
        )
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc) or "Contact is not allowed for this opportunity")
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc) or "Opportunity not found")
    db.commit()
    return OutreachCreated(
        outreach_id=po_record.id,
        status=po_record.outreach_status,
        channel=po_record.channel,
    )


@router.get("/opportunities")
def my_external_opportunities(
    _request: Request,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List external discovery requests the current user has made (masked).

    Never exposes provider contacts, URLs, phones, emails, or exact addresses.
    """
    rows = db.execute(
        select(ProviderOutreach, ExternalOpportunity)
        .join(ExternalOpportunity, ProviderOutreach.opportunity_id == ExternalOpportunity.id)
        .where(ProviderOutreach.requested_by_user_id == user.id)
        .order_by(ExternalOpportunity.discovered_at.desc())
        .limit(50)
    ).all()
    out = []
    for po, opp in rows:
        out.append(
            {
                "opportunity_id": opp.id,
                "external_opportunity_id": opp.external_opportunity_id,
                "status": opp.status,
                "verification_status": opp.verification_status,
                "approx_location": opp.approx_location,
                "outreach_status": po.outreach_status,
                "provider_response": po.provider_response or "NO_RESPONSE",
                "requested_at": po.requested_at.isoformat() if po.requested_at else None,
                "masked": True,
            }
        )
    return out


@admin_router.get("/opportunities/{opportunity_id}/trust", dependencies=[Depends(require_super_admin)])
def opportunity_trust_state(opportunity_id: int, db: Session = Depends(get_db)) -> dict:
    """ZR-EXT-DQ-001 SS10.3, read-only: every trust dimension of one candidate, explicit about what is
    missing or unknown. Never returns a provider contact, an exact address or owner data."""
    from app.services.external_trust_state import describe

    opp = db.get(ExternalOpportunity, opportunity_id)
    if opp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")
    from app.services import external_location_verification as locv

    loc_state, loc_reasons = locv.location_state(db, opp)
    out = describe(opp, registry.get(opp.source_id), location_state=loc_state)
    out["location"] = locv.describe_location(db, opp)  # state, reasons, public precision; never the private point
    out["crossListingConflicts"] = len(locv.cross_listing_conflicts(db, opp))
    from app.services.external_location_quality import assess_location

    # The exact address stays server-side: only the quality verdict leaves.
    exact = decrypt_contact(opp.exact_address_encrypted) if opp.exact_address_encrypted else None
    loc = assess_location(exact)
    out["locationEvidence"] = loc.state
    out["exactLocationClaimAllowed"] = loc_state == "CORROBORATED"  # a geocode alone is never proof (SS7.1)
    out["reasonCodes"] = [*dict.fromkeys([*out["reasonCodes"], *loc.reasons, *loc_reasons])]
    return out


@admin_router.get("/operations-queue", dependencies=[Depends(require_super_admin)])
def operations_queue(days: int = 30, db: Session = Depends(get_db)) -> dict:
    """ZR-EXT-OC-002 SS12: why contact and introductions are blocked, and whether any integrity measure is off target.
    Read-only: there is no approve, override or "force allow" here, by design."""
    from app.services.oc_metrics import metrics

    return metrics(db, days=max(1, min(days, 365)))


@admin_router.get("/metrics", dependencies=[Depends(require_super_admin)])
def external_search_metrics(
    request: Request,
    admin: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict:
    """ZR-AI-SEARCH-001 Section 16 operational metrics (super-admin only)."""
    from app.services.external_search_metrics import external_search_metrics as compute

    days = int(request.query_params.get("days", 30))
    return compute(db, days=days)


@admin_router.get("/outreach")
def external_outreach_queue(
    request: Request,
    admin: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Pending provider outreach requests across users (admin queue)."""
    limit = min(int(request.query_params.get("limit", 50)) or 50, 50)
    rows = db.execute(
        select(ProviderOutreach, ExternalOpportunity)
        .join(ExternalOpportunity, ProviderOutreach.opportunity_id == ExternalOpportunity.id)
        .where(ProviderOutreach.outreach_status == "PENDING")
        .order_by(ProviderOutreach.requested_at.asc())
        .limit(limit)
    ).all()
    if not rows:
        return []

    user_ids = {po.requested_by_user_id for po, _ in rows}
    users = {
        u.id: u
        for u in db.scalars(select(UserAccount).where(UserAccount.id.in_(user_ids))).all()
    }
    out = []
    for po, opp in rows:
        usr = users.get(po.requested_by_user_id)
        out.append(
            {
                "outreach_id": po.id,
                "opportunity_id": opp.id,
                "external_opportunity_id": opp.external_opportunity_id,
                "status": opp.status,
                "verification_status": opp.verification_status,
                "approx_location": opp.approx_location,
                "channel": po.channel,
                "outreach_status": po.outreach_status,
                "requested_at": po.requested_at.isoformat() if po.requested_at else None,
                "requested_by_user_id": po.requested_by_user_id,
                "requested_by_email": usr.email if usr else None,
                **_room_summary(opp),
            }
        )
    return out


def _room_summary(opp: ExternalOpportunity) -> dict:
    """What the operator needs to recognise the room. No contact or address."""
    return {
        "source_id": opp.source_id,
        "room_type": opp.room_type,
        "inventory_scope": opp.inventory_scope,
        "advertised_price_minor": opp.advertised_price_minor,
        "advertised_price_currency": opp.advertised_price_currency,
        "price_period": opp.price_period,
        "provider_name": opp.provider_name,
        "contact_available": bool(decrypt_contact(opp.provider_contact_encrypted).strip()),
    }


def _outreach_or_404(db: Session, outreach_id: int) -> ProviderOutreach:
    po = db.get(ProviderOutreach, outreach_id)
    if po is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Outreach request not found")
    return po


@admin_router.get("/outreach/{outreach_id}")
def external_outreach_detail(
    outreach_id: int, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict:
    """Everything stored about one request, including the provider's contact, so the operator can
    send the invitation. Reading the contact is audited (who, which request)."""
    po = _outreach_or_404(db, outreach_id)
    opp = po.opportunity
    log_external_search_event(
        db, action="outreach.admin_viewed_contact", resource_type="provider_outreach",
        resource_id=str(po.id), correlation_id=get_correlation_id(request), reason=f"admin:{admin.id}",
    )
    db.commit()
    return {
        "outreach_id": po.id,
        "opportunity_id": opp.id,
        "external_opportunity_id": opp.external_opportunity_id,
        "outreach_status": po.outreach_status,
        "provider_response": po.provider_response,
        "channel": po.channel,
        "requested_at": po.requested_at.isoformat() if po.requested_at else None,
        "outreach_sent_at": po.outreach_sent_at.isoformat() if po.outreach_sent_at else None,
        "approx_location": opp.approx_location,
        "exact_address": decrypt_contact(opp.exact_address_encrypted) or None,
        "source_url": decrypt_contact(opp.source_url_encrypted) or None,
        "provider_contact": decrypt_contact(opp.provider_contact_encrypted) or None,
        "internal_listing_id": opp.internal_listing_id,
        "verification_status": opp.verification_status,
        **_room_summary(opp),
    }


class _SendInvitationIn(_BaseModel):
    model_config = _ConfigDict(extra="forbid")
    # Only for a request whose source gave no contact: the operator supplies one.
    contact_email: str | None = _Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@admin_router.post("/outreach/{outreach_id}/send")
def external_outreach_send(
    outreach_id: int, payload: _SendInvitationIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict:
    """Send the provider invitation now (instead of waiting for the hourly job). Runs the same
    rights, market and suppression checks as the job; only a PENDING request can be sent."""
    from app.services.external_outreach import OUTREACH_FLAG
    from app.services.external_search_crypto import encrypt_optional
    from app.services.feature_flags import is_enabled
    from app.services.provider_journey import email_dispatch

    po = _outreach_or_404(db, outreach_id)
    if po.outreach_status != "PENDING":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already {po.outreach_status}; nothing to send")
    if not is_enabled(db, OUTREACH_FLAG):
        raise HTTPException(status.HTTP_409_CONFLICT, "Provider outreach is not switched on")
    opp = po.opportunity
    if not decrypt_contact(opp.provider_contact_encrypted).strip():
        if not payload.contact_email:
            raise HTTPException(status.HTTP_409_CONFLICT, "No contact on file for this provider; enter an email")
        opp.provider_contact_encrypted = encrypt_optional(payload.contact_email)
        log_external_search_event(
            db, action="outreach.admin_added_contact", resource_type="provider_outreach",
            resource_id=str(po.id), correlation_id=get_correlation_id(request), reason=f"admin:{admin.id}",
        )
    from app.services import contact_policy
    from app.services.outreach_templates import TEMPLATE_VERSION as _TEMPLATE_VERSION

    decision = contact_policy.decide_contact(db, opp, template_version=_TEMPLATE_VERSION, channel=po.channel)
    if not decision.allowed:
        po.outreach_status = "SUPPRESSED"
        log_external_search_event(
            db, action="outreach.blocked.contact_policy", resource_type="provider_outreach", resource_id=str(po.id),
            correlation_id=get_correlation_id(request), reason=f"admin:{admin.id};{decision.decision}:{';'.join(decision.reasons)}"[:400],
        )
        db.commit()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {"decision": decision.decision, "reasons": decision.reasons})
    try:
        outreach_service.send_outreach(db, po, dispatch=email_dispatch)
    except Exception:
        po.outreach_status = "FAILED"
        log_external_search_event(
            db, action="outreach.failed", resource_type="provider_outreach",
            resource_id=str(po.id), correlation_id=get_correlation_id(request), reason=f"admin:{admin.id}",
        )
    log_external_search_event(
        db, action="outreach.admin_send", resource_type="provider_outreach", resource_id=str(po.id),
        correlation_id=get_correlation_id(request), reason=f"admin:{admin.id};result={po.outreach_status}",
    )
    db.commit()
    return {"outreach_id": po.id, "outreach_status": po.outreach_status}


@admin_router.get("/registry", dependencies=[Depends(require_super_admin)])
def source_rights_registry_list(
    request: Request,
    admin: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Source Rights Registry entries (super-admin only)."""
    stmt = select(SourceRightRegistry).order_by(SourceRightRegistry.source_id)
    source_id = request.query_params.get("source_id")
    if source_id:
        stmt = stmt.where(SourceRightRegistry.source_id == source_id)
    rules = db.scalars(stmt.limit(100)).all()
    out = []
    for r in rules:
        out.append(
            {
                "source_id": r.source_id,
                "source_name_internal": r.source_name_internal,
                "status": r.status,
                "acquisition_mode": r.acquisition_mode,
                "territories": r.territories,
                "legal_approved": r.legal_approved,
                "security_approved": r.security_approved,
                "display_permitted": r.display_permitted,
                "masking_permitted": r.masking_permitted,
                "contact_extraction_permitted": r.contact_extraction_permitted,
                "outreach_permitted": r.outreach_permitted,
                "outreach_channels": r.outreach_channels,
                "terms_reference": r.terms_reference,
            }
        )
    return out


@admin_router.post("/feeds/{source_id}/upload", dependencies=[Depends(require_super_admin)])
async def upload_partner_feed(
    source_id: str,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    """Apply an uploaded partner feed file (e.g. a UK agent's BLM export) as
    that partner's current inventory. Same rules as the scheduled pull: the
    source must be an ACTIVE, approved PARTNER_FEED. ``?format=`` overrides
    the registry's feed_format (JSON | CSV | BLM | RESO)."""
    src = db.scalar(select(SourceRightRegistry).where(SourceRightRegistry.source_id == source_id))
    if src is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    fmt = (request.query_params.get("format") or src.feed_format or "").upper()
    if fmt not in FEED_FORMATS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Set the feed format to one of {', '.join(FEED_FORMATS)}",
        )
    content = await file.read(MAX_FEED_BYTES + 1)
    if len(content) > MAX_FEED_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Feed file is larger than 20 MB")
    try:
        items = parse_feed(content, fmt)
        result = partner_feed_adapter.sync_snapshot(
            db, source_id=source_id, items=items, correlation_id=get_correlation_id(request)
        )
    except FeedFormatError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Couldn't read the feed: {exc}")
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc))
    db.commit()
    return {"source_id": source_id, "format": fmt, "listings": len(items), **result}


@admin_router.put("/registry/{source_id}", dependencies=[Depends(require_super_admin)])
def upsert_source_rights(
    source_id: str,
    payload: SourceRegistryUpsert,
    request: Request,
    admin: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Create or update a Source Rights Registry row (super admin only).

    A source is used only when status is ACTIVE and both approvals are set;
    the change is audited and takes effect immediately."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,99}", source_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "source_id must be lowercase letters, digits, '_', '-' or '.'")
    if payload.feed_url:
        ok, reason = validate_fetch_url(payload.feed_url)
        if not ok or not payload.feed_url.startswith("https://"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"feed_url must be a public https URL ({reason or 'https required'})")
    if payload.status == "ACTIVE" and not (payload.legal_approved and payload.security_approved):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "An ACTIVE source needs both legal and security approval")
    if payload.acquisition_mode == "PUBLIC_FETCH" and not payload.site_domain:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A PUBLIC_FETCH source needs its site_domain")

    row = db.scalar(select(SourceRightRegistry).where(SourceRightRegistry.source_id == source_id))
    before = None if row is None else f"{row.status} legal={row.legal_approved} security={row.security_approved}"
    if row is None:
        row = SourceRightRegistry(source_id=source_id)
        db.add(row)
    approvals_changed = row.legal_approved != payload.legal_approved or row.security_approved != payload.security_approved
    for field, value in payload.model_dump().items():
        setattr(row, field, value)
    if approvals_changed:
        row.terms_reviewed_at = datetime.now(_tz.utc)
    db.flush()
    log_external_search_event(
        db,
        action="source_registry.upserted",
        resource_type="source_right_registry",
        resource_id=source_id,
        correlation_id=get_correlation_id(request),
        reason=f"admin:{admin.id} before=[{before}] after=[{row.status} legal={row.legal_approved} security={row.security_approved}]",
    )
    db.commit()
    registry.invalidate()
    return {"source_id": source_id, "status": row.status, "active": registry.get(source_id) is not None}


# ---------------------------------------------------------------------------
# Renter: my requests, controlled introduction, release, reports, claim
# (ZR-AI-SEARCH-001 Sections 9 and 11)
# ---------------------------------------------------------------------------

from typing import Literal as _Literal  # noqa: E402


from app.models.external_search import ExternalMarketLegalPack  # noqa: E402
from app.services import provider_journey as _journey  # noqa: E402


class _MessageIn(_BaseModel):
    model_config = _ConfigDict(extra="forbid")
    body: str = _Field(..., min_length=1, max_length=5000)


class _ReportIn(_BaseModel):
    model_config = _ConfigDict(extra="forbid")
    reason: _Literal["STALE", "INACCURATE", "SUSPICIOUS", "OTHER"]
    note: str = _Field(default="", max_length=1000)


class _ClaimIn(_BaseModel):
    model_config = _ConfigDict(extra="forbid")
    token: str = _Field(..., min_length=10, max_length=400)


def _my_outreach(db: Session, user: UserAccount, outreach_id: int) -> ProviderOutreach:
    po = db.get(ProviderOutreach, outreach_id)
    if po is None or po.requested_by_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found")
    return po


@router.get("/requests")
def my_requests(user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    """The renter's contact requests: status, provider response, the
    Zoiko-mediated thread and contact-release state."""
    return _journey.renter_requests(db, user.id)


@router.post("/requests/{outreach_id}/messages")
def renter_message(
    outreach_id: int, payload: _MessageIn,
    user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db),
) -> dict:
    po = _my_outreach(db, user, outreach_id)
    try:
        _journey.send_message(db, po, sender="RENTER", body=payload.body, user_id=user.id)
    except (PermissionError, ValueError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    db.commit()
    return _journey.renter_request_view(db, po)


@router.post("/requests/{outreach_id}/release")
def renter_release_consent(
    outreach_id: int, user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db),
) -> dict:
    po = _my_outreach(db, user, outreach_id)
    try:
        _journey.consent_to_release(db, po, side="RENTER")
    except PermissionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    db.commit()
    return _journey.renter_request_view(db, po)


@router.post("/opportunities/{opportunity_id}/report")
def report_opportunity(
    opportunity_id: int, payload: _ReportIn, request: Request,
    user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db),
) -> dict:
    """Section 16: a renter reports a stale, inaccurate or suspicious lead."""
    from app.models.external_search import ExternalOpportunityReport

    opp = db.get(ExternalOpportunity, opportunity_id)
    if opp is None or (opp.discovered_by_user_id not in (None, user.id)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")
    _rate_limit_or_raise(request, user.id, resource="report")
    row = ExternalOpportunityReport(opportunity_id=opp.id, reporter_user_id=user.id,
                                    reason=payload.reason, note=payload.note.strip())
    db.add(row)
    suppressed = False
    if payload.reason in ("STALE", "INACCURATE", "SUSPICIOUS") and opp.status in ("EXTERNAL_DISCOVERED", "OUTREACH_PENDING"):
        # ZR-EXT-DQ-001 SS10.2: a stale / mislocated / fraud report withdraws the card at once (precaution);
        # no pending introduction can be redeemed while it stands.
        from app.services.source_events import purge_listing_copies, revoke_pending_introductions

        opp.status = "BLOCKED"
        revoke_pending_introductions(db, opp, datetime.now(_tz.utc))
        purge_listing_copies(db, opp)
        suppressed = True
    db.flush()
    log_external_search_event(
        db, action="external_opportunity.reported", resource_type="external_opportunity",
        resource_id=str(opp.id), correlation_id=get_correlation_id(request),
        reason=f"user:{user.id};reason={payload.reason};precautionary_suppression={suppressed}",
    )
    db.commit()
    return {"reported": True}


@router.post("/claim")
def claim_room(
    payload: _ClaimIn, request: Request,
    user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db),
) -> dict:
    """Claim & List: a provider who accepted signs in and claims the room; a
    DRAFT listing they own is created for the standard checks and Listing Fee."""
    try:
        po = db.get(ProviderOutreach, _journey.resolve_provider_token(db, payload.token))
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc))
    if po is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found")
    try:
        listing = _journey.claim(db, po, user, correlation_id=get_correlation_id(request))
    except PermissionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    db.commit()
    return {"listing_id": listing.id, "slug": listing.slug, "state": listing.state}


# ---------------------------------------------------------------------------
# Admin: market legal packs, suppression, verification domains, takedowns
# ---------------------------------------------------------------------------

class _MarketPackIn(_BaseModel):
    model_config = _ConfigDict(extra="forbid")
    status: _Literal["DRAFT", "ACTIVE", "SUSPENDED"] = "DRAFT"
    legal_approved: bool = False
    privacy_approved: bool = False
    commercial_approved: bool = False
    external_search_enabled: bool = False
    public_visitor_search_enabled: bool = False
    public_fetch_enabled: bool = False
    provider_outreach_enabled: bool = False
    permitted_outreach_channels: list[_Literal["EMAIL", "SMS", "PLATFORM_MESSAGE", "TELEPHONE"]] = _Field(default_factory=list)
    direct_contact_release_enabled: bool = False
    referral_fees_enabled: bool = False
    sensitive_filters_enabled: bool = False
    prohibited_search_terms: list[str] = _Field(default_factory=list, max_length=200)
    lawful_basis_note: str = _Field(default="", max_length=5000)
    privacy_notice_url: str | None = _Field(default=None, max_length=500, pattern=r"^https://")
    sender_legal_entity: str = _Field(default="Zoiko Realty Group Inc.", min_length=2, max_length=200)
    lead_protection_days: int | None = _Field(default=None, ge=0, le=730)
    terms_version: str = _Field(default="1", min_length=1, max_length=40)


@admin_router.get("/market-packs", dependencies=[Depends(require_super_admin)])
def list_market_packs(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(ExternalMarketLegalPack).order_by(
        ExternalMarketLegalPack.market_code, ExternalMarketLegalPack.version.desc())).all()
    return [{c.name: getattr(r, c.name) for c in ExternalMarketLegalPack.__table__.columns} for r in rows]


@admin_router.put("/market-packs/{market_code}", dependencies=[Depends(require_super_admin)])
def publish_market_pack(
    market_code: str, payload: _MarketPackIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict:
    """Section 13: every change is a NEW version (history is kept). An ACTIVE
    pack needs Legal, Privacy and Commercial approval; referral fees stay off
    until the payment specification is amended (ZR-PAY-CFG-001)."""
    from sqlalchemy import func as _func

    from app.services.external_providers import normalize_country

    market = normalize_country(market_code)
    if not market:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown market code")
    if payload.status == "ACTIVE" and not (payload.legal_approved and payload.privacy_approved and payload.commercial_approved):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "An ACTIVE pack needs Legal, Privacy and Commercial approval")
    if payload.referral_fees_enabled:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Referral fees stay disabled until the payment configuration (ZR-PAY-CFG-001) is formally amended",
        )
    version = (db.scalar(select(_func.max(ExternalMarketLegalPack.version)).where(
        ExternalMarketLegalPack.market_code == market)) or 0) + 1
    approved = payload.status == "ACTIVE"
    fields = payload.model_dump()
    fields["prohibited_search_terms"] = [t.strip().lower() for t in payload.prohibited_search_terms if t.strip()]
    pack = ExternalMarketLegalPack(
        market_code=market, version=version,
        approved_by=(admin.email or f"admin:{admin.id}") if approved else None,
        approved_at=datetime.now(_tz.utc) if approved else None,
        **fields,
    )
    db.add(pack)
    db.flush()
    log_external_search_event(
        db, action="market_pack.published", resource_type="external_market_legal_pack", resource_id=f"{market}:v{version}",
        correlation_id=get_correlation_id(request), reason=f"admin:{admin.id};status={payload.status}",
    )
    db.commit()
    return {"market_code": market, "version": version, "status": pack.status}


class _SuppressIn(_BaseModel):
    model_config = _ConfigDict(extra="forbid")
    contact: str | None = _Field(default=None, max_length=320)
    source_id: str | None = _Field(default=None, max_length=100)
    note: str = _Field(default="", max_length=500)


@admin_router.post("/suppressions")
def add_suppression(
    payload: _SuppressIn, admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict:
    """Record an opt-out received outside the link (email reply, phone call)."""
    row = _journey.suppress(db, contact=payload.contact, source_id=payload.source_id,
                            reason="OPT_OUT", note=payload.note, created_by=f"admin:{admin.id}")
    if row is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Give a contact or a source_id")
    db.commit()
    return {"suppressed": True, "id": row.id}


class _EvidenceIn(_BaseModel):
    model_config = _ConfigDict(extra="forbid")
    evidence: str = _Field(..., min_length=3, max_length=2000)


def _opportunity_or_404(db: Session, opportunity_id: int) -> ExternalOpportunity:
    opp = db.get(ExternalOpportunity, opportunity_id)
    if opp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found")
    return opp


@admin_router.post("/opportunities/{opportunity_id}/payment-authority", dependencies=[Depends(require_super_admin)])
def record_payment_authority(opportunity_id: int, request: Request, db: Session = Depends(get_db)) -> dict:
    """Section 11.1: the separate authority to receive payment (checked by an
    operator); payment instructions stay blocked until it is recorded."""
    opp = _opportunity_or_404(db, opportunity_id)
    try:
        outreach_service.record_payment_receipt_authority(db, opp, correlation_id=get_correlation_id(request))
    except PermissionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    db.commit()
    return {"payment_receipt_authority_verified": True}


@admin_router.post("/opportunities/{opportunity_id}/sublet-permission", dependencies=[Depends(require_super_admin)])
def record_sublet_permission(
    opportunity_id: int, payload: _EvidenceIn, request: Request, db: Session = Depends(get_db),
) -> dict:
    opp = _opportunity_or_404(db, opportunity_id)
    try:
        outreach_service.record_sublet_permission(db, opp, evidence=payload.evidence,
                                                  correlation_id=get_correlation_id(request))
    except (PermissionError, ValueError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    db.commit()
    return {"sublet_permission_verified": True}


class _TakedownIn(_BaseModel):
    model_config = _ConfigDict(extra="forbid")
    note: str = _Field(..., min_length=3, max_length=1000)


@admin_router.post("/registry/{source_id}/takedown", dependencies=[Depends(require_super_admin)])
def source_takedown(
    source_id: str, payload: _TakedownIn, request: Request,
    admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db),
) -> dict:
    """Section 16 source takedown/complaint: suspend the source at once and
    withdraw its unrequested leads."""
    row = db.scalar(select(SourceRightRegistry).where(SourceRightRegistry.source_id == source_id))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    row.status = "SUSPENDED"
    withdrawn = 0
    for opp in db.scalars(select(ExternalOpportunity).where(
        ExternalOpportunity.source_id == source_id, ExternalOpportunity.status == "EXTERNAL_DISCOVERED")):
        opp.status = "BLOCKED"
        withdrawn += 1
    log_external_search_event(
        db, action="source.takedown", resource_type="source_right_registry", resource_id=source_id,
        correlation_id=get_correlation_id(request),
        reason=f"admin:{admin.id};withdrawn={withdrawn};note={payload.note[:200]}",
    )
    db.commit()
    registry.invalidate()
    return {"source_id": source_id, "status": "SUSPENDED", "withdrawn_leads": withdrawn}


@router.post("/listings/{listing_id}/confirm-availability")
def confirm_listing_availability(
    listing_id: str, request: Request,
    user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db),
) -> dict:
    """Section 5.1 freshness: the host reconfirms their published listing is
    still available; recently confirmed listings rank higher in search."""
    from app.models.listing import Listing

    listing = db.get(Listing, listing_id)
    if listing is None or not user.party_id or listing.party_id != user.party_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
    try:
        orchestrator.confirm_availability(db, listing_id, confirmed_by_party_id=user.party_id,
                                          correlation_id=get_correlation_id(request))
    except PermissionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    db.commit()
    return {"listing_id": listing_id, "availability_confirmed_at": listing.availability_confirmed_at.isoformat()}


@admin_router.get("/protocol-config", dependencies=[Depends(require_super_admin)])
def protocol_config() -> dict:
    """Appendix A minimum production configuration, as enforced."""
    from app.services.search_protocol_config import effective_protocol_config

    return effective_protocol_config()
