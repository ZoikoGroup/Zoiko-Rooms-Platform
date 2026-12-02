"""Event taxonomy for the external search / release flow (ZR-SEARCH-003 SS21).

Every event carries trace_id, market, policy_version and actor type, and never
raw personal data. Only names from the spec's taxonomy may be emitted; an
unknown name is a programming error, not a silent new event type.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.services.audit_ext import log_external_search_event

POLICY_VERSION = "ZR-SEARCH-003/3.0"

EVENTS = frozenset({
    "search_started", "internal_search_completed", "internal_zero_confirmed",
    "external_discovery_requested", "source_access_denied", "external_candidate_found",
    "candidate_deduped", "provider_outreach_authorized", "invitation_sent",
    "invitation_declined", "agreement_executed", "provider_verified",
    "renter_permission_granted", "introduction_release_denied", "introduction_released",
    "source_takedown_completed",
    # Operational additions this build needs, named in the same style.
    "search_indeterminate", "listing_authority_defect", "renter_permission_revoked",
    "agreement_webhook_rejected", "introduction_redeemed", "introduction_redeem_denied",
    "agreement_sent", "agreement_send_blocked", "introduction_delivery_failed",
    "introduction_prior_exposure_recorded",
})
ACTORS = frozenset({"renter", "provider", "system", "visitor"})
# Values placed in an event must not look like contact data.
_PII = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|(?:\+?\d[\s().-]?){9,}")


def emit(
    db: Session | None,
    name: str,
    *,
    trace_id: str,
    market: str | None,
    actor: str,
    resource_type: str,
    resource_id: str,
    detail: str = "",
) -> None:
    if name not in EVENTS:
        raise ValueError(f"unknown external event: {name}")
    if actor not in ACTORS:
        raise ValueError(f"unknown actor type: {actor}")
    if _PII.search(detail):
        raise ValueError("event detail must not contain contact data")
    reason = f"trace={trace_id or '-'};market={market or '-'};policy={POLICY_VERSION};actor={actor}"
    if detail:
        reason += f";{detail}"
    log_external_search_event(
        db, action=f"external.{name}", resource_type=resource_type, resource_id=resource_id,
        correlation_id=trace_id or "", reason=reason,
    )
