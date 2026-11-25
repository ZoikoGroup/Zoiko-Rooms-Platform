"""Anonymous room search for the Zoiko Rooms marketing website
(ZR-AI-SEARCH-001, same waterfall as the signed-in assistant).

Zoiko Rooms listings first; only when there are none, approved external
sources as masked "Not verified by Zoiko Rooms" cards. Differences from the
signed-in search, all intentional:

* No login. Nothing is stored for the visitor: external cards carry no
  opportunity id, and asking Zoiko Rooms to contact a provider requires
  signing in on the platform (consent and ownership need an account).
* External results need their own flag (external.public_search_fallback) on
  top of external.search_fallback, so anonymous traffic cannot spend external
  search credits unless that is switched on.
* Rate limited per visitor with the shared Postgres-backed budget. The
  website's server calls this endpoint server-to-server, so it authenticates
  with PUBLIC_SEARCH_SERVICE_TOKEN and passes a hashed visitor id in
  X-Visitor-Id; any other caller is limited by its own IP.
* Only a fixed set of listing fields is returned (no ranking internals).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.correlation import get_correlation_id
from app.db.session import get_db
from app.schemas.external_search import ExternalCardResult
from app.services.feature_flags import is_enabled
from app.services.public_rate_limit import check_public_rate_limit
from app.models.external_release import InternalSearchProof
from app.services.external_events import emit
from app.services.search_orchestrator import SearchQuery, orchestrator, section_15_fields
from app.services.web_search_eligibility import authority_defect_listing_ids
from app.services.website_card_handle import seal
from app.services.search_proof import sign_zero_match, verify_zero_match, web_criteria

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/public/rooms", tags=["public-room-search"])

# ZR-SEARCH-003 Appendix D, ZR-SRCH-001 (website channel only).
INDETERMINATE_STATE = "INDETERMINATE"
INDETERMINATE_DISCLOSURE = (
    "We couldn't complete your search right now. Please try again. "
    "We have not checked external sources."
)

PUBLIC_EXTERNAL_FLAG = "external.public_search_fallback"
SIGN_IN_TO_CONTACT = (
    "To ask Zoiko Rooms to contact a provider, sign in to your Zoiko Rooms account."
)
# Listing fields a visitor may see; everything else (ranking signals,
# internal timestamps) stays server-side.
PUBLIC_LISTING_FIELDS = (
    "id", "slug", "name", "city", "roomType", "propertyType", "pricePerMonth",
    "currency", "verificationStatus", "amenities", "rating", "reviewCount",
    "availabilityConfirmedAt",
)
_VISITOR_ID = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


class PublicRoomSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str = Field(..., min_length=1, max_length=120)
    country: str = Field(..., min_length=1, max_length=80)
    q: str | None = Field(default=None, max_length=200)
    min_price: int | None = Field(default=None, ge=0)
    max_price: int | None = Field(default=None, ge=0)
    room_type: str | None = Field(default=None, max_length=60)


class PublicRoomSearchResponse(BaseModel):
    query_id: str | None = None
    search_route: str | None = None
    external_search_status: str | None = None
    state: str
    internal_matches: int
    internal_results: list[dict]
    external_matches: list[ExternalCardResult]
    disclosure_text: str
    contact_note: str | None = None
    # ZR-SEARCH-003 Appendix D code for the state the website should explain.
    message_code: str | None = None
    # Opaque sealed handles, one per external card in the same order. A signed-in
    # renter exchanges one for a contactable opportunity (external_release /claim-card).
    external_handles: list[str] = []


# Appendix D customer copy, keyed by code, so the website renders the approved wording.
MESSAGE_COPY = {
    "ZR-SRCH-001": INDETERMINATE_DISCLOSURE,
    "ZR-SRCH-002": (
        "No verified Zoiko Rooms listings match your filters. You can change your "
        "search or request an external search."
    ),
    "ZR-EXT-003": (
        "This opportunity comes from an external source. Availability and authority "
        "to list have not yet been verified."
    ),
}


def _message_code(state: str, has_external: bool) -> str | None:
    if state == INDETERMINATE_STATE:
        return "ZR-SRCH-001"
    if state == "INTERNAL_ZERO":
        return "ZR-SRCH-002"
    if state == "EXTERNAL_DISCOVERED" and has_external:
        return "ZR-EXT-003"
    return None


def _principal(request: Request, service_token: str | None, visitor_id: str | None) -> str:
    """Rate-limit identity. A trusted website server (valid service token)
    names the visitor; anyone else is bucketed by their own IP, and a visitor
    id without a valid token is ignored so it cannot be used to dodge limits."""
    expected = settings.public_search_service_token
    trusted = bool(expected) and bool(service_token) and hmac.compare_digest(service_token, expected)
    if trusted and visitor_id and _VISITOR_ID.match(visitor_id):
        return f"rooms:visitor:{visitor_id}"
    # Deployed behind a reverse proxy, the direct peer is the proxy, so use the
    # first X-Forwarded-For hop when present (same rule as public_assistant).
    forwarded = request.headers.get("x-forwarded-for")
    ip = (forwarded.split(",")[0].strip() if forwarded else "") or (
        request.client.host if request.client else "unknown"
    )
    return "rooms:ip:" + hashlib.sha256(ip.encode()).hexdigest()[:32]


@router.post("/search", response_model=PublicRoomSearchResponse)
def public_room_search(
    payload: PublicRoomSearchRequest,
    request: Request,
    db: Session = Depends(get_db),
    x_service_token: str | None = Header(default=None),
    x_visitor_id: str | None = Header(default=None),
) -> PublicRoomSearchResponse:
    allowed = check_public_rate_limit(
        db,
        principal=_principal(request, x_service_token, x_visitor_id),
        limit=settings.public_room_search_rate_limit_max,
        window_seconds=settings.public_room_search_rate_limit_window_seconds,
    )
    db.commit()  # persist the shared counter
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many searches. Please wait a moment and try again.",
        )

    query = SearchQuery(
        q=payload.q,
        city=payload.city.strip(),
        country=payload.country.strip(),
        min_price=payload.min_price,
        max_price=payload.max_price,
        room_type=payload.room_type,
        limit_internal=20,
        limit_external=10,
    )
    # ZR-SEARCH-003 D01 (website only): probe internal inventory first. A failed
    # probe is INDETERMINATE, never zero, and external sources are not checked.
    criteria = web_criteria(query)
    probe_id = f"q_{uuid4().hex[:16]}"
    try:
        probe_rows = orchestrator._search_internal(db, query)["rows"]
        probe_defects = authority_defect_listing_ids(db, [r["id"] for r in probe_rows])
        internal_count = len(probe_rows) - len(probe_defects)
    except Exception:  # noqa: BLE001 -- any failure must not read as "no rooms"
        logger.exception("website internal search failed; external fallback suppressed")
        db.rollback()
        emit(db, "search_indeterminate", trace_id=get_correlation_id(request), market=None,
             actor="visitor", resource_type="search", resource_id=probe_id,
             detail="internal_search_failed;external_not_checked;channel=website")
        db.commit()
        return PublicRoomSearchResponse(
            query_id=probe_id,
            search_route="NONE",
            external_search_status="INTERNAL_SEARCH_FAILED",
            state=INDETERMINATE_STATE,
            internal_matches=0,
            internal_results=[],
            external_matches=[],
            disclosure_text=INDETERMINATE_DISCLOSURE,
            message_code="ZR-SRCH-001",
        )

    allow_external = is_enabled(db, PUBLIC_EXTERNAL_FLAG)
    if internal_count == 0 and allow_external:
        # External discovery needs a signed, unexpired proof of a complete zero.
        proof = sign_zero_match(probe_id, criteria, internal_count)
        if not verify_zero_match(proof, criteria):
            allow_external = False
        else:
            db.add(InternalSearchProof(
                search_id=proof.search_id, channel="website", filter_hash=proof.filter_hash,
                snapshot_version=proof.snapshot_version, eligible_count=0,
                checked_at=proof.checked_at, signature=proof.signature,
            ))
            emit(db, "internal_zero_confirmed", trace_id=get_correlation_id(request), market=None,
                 actor="visitor", resource_type="search", resource_id=probe_id,
                 detail=f"snapshot={proof.snapshot_version};filter={proof.filter_hash[:16]};channel=website")
    elif internal_count > 0:
        allow_external = False

    result = orchestrator.search(
        db,
        query,
        correlation_id=get_correlation_id(request),
        allow_external=allow_external,
        public_visitor=True,
    )
    disc = result.discovery
    state_value, route, ext_status = disc.state.value, disc.search_route, disc.external_search_status
    disclosure, matches = disc.disclosure_text, disc.internal_matches

    # T05: a room whose authority was verified and later lapsed stops qualifying.
    rows = result.internal_results
    defects = authority_defect_listing_ids(db, [r["id"] for r in rows]) if rows else set()
    if defects:
        for listing_id in sorted(defects):
            emit(db, "listing_authority_defect", trace_id=get_correlation_id(request), market=None,
                 actor="system", resource_type="listing", resource_id=str(listing_id),
                 detail="listing_authority_not_current;excluded;channel=website")
        rows = [r for r in rows if r["id"] not in defects]
        matches = max(0, matches - len(defects))
        if matches == 0 and state_value == "INTERNAL_VERIFIED":
            state_value, route, ext_status = "INTERNAL_ZERO", "NONE", "INTERNAL_ELIGIBILITY_FILTERED"
            disclosure = MESSAGE_COPY["ZR-SRCH-002"]
    # The orchestrator's audit rows and nothing else are kept for visitors.
    db.commit()

    # Visitor cards are never stored, so stamp the discovery time here
    # (Section 7.3: "discovered on [date/time]").
    discovered_at = datetime.now(timezone.utc)
    external = [
        ExternalCardResult.model_validate(
            {
                **card.model_dump(),
                "last_seen_at": card.last_seen_at or discovered_at,
                **section_15_fields(card, None, card.last_seen_at or discovered_at),
            }
        )
        for card in disc.external_matches
    ]
    # One sealed handle per external card (same order) so a signed-in renter can
    # act on it; the private source record never leaves the server.
    privates = result.external_private
    handles = [
        seal(card, privates[i] if i < len(privates) else None)
        for i, card in enumerate(disc.external_matches)
    ]
    return PublicRoomSearchResponse(
        external_handles=handles,
        query_id=disc.query_id,
        search_route=route,
        external_search_status=ext_status,
        state=state_value,
        internal_matches=matches,
        internal_results=[
            {k: row.get(k) for k in PUBLIC_LISTING_FIELDS} for row in rows
        ],
        external_matches=external,
        disclosure_text=disclosure,
        contact_note=SIGN_IN_TO_CONTACT if external else None,
        message_code=_message_code(state_value, bool(external)),
    )
