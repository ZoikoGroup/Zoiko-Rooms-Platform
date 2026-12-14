"""Derive an external conversion case's state from the records that already
exist (ZR-SEARCH-003 SS9), without changing the outreach code the assistant
shares.

``sync_case`` is idempotent and forward-only: it walks the chain
DISCOVERED -> ... -> PROVIDER_VERIFIED for as long as each step's evidence is
present, stops at the first missing one, and never moves a case backward or
past PROVIDER_VERIFIED (permission, authorization and release are driven by the
renter routes). A source takedown, decline, suppression or duplicate ends the
case in the matching terminal state.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.external_release import ExternalConversionCase, ProviderAgreement
from app.models.external_search import ExternalOpportunity, ProviderOutreach
from app.services.external_conversion import STATES, TERMINALS, can_transition, transition
from app.services.source_rights_registry import registry

# Derivation never advances beyond this; later steps belong to the renter routes.
CEILING = "PROVIDER_VERIFIED"
_VERIFIED_STATUSES = ("VERIFIED_AUTHORITY",)


def _outreaches(db: Session, opp: ExternalOpportunity) -> list[ProviderOutreach]:
    return db.query(ProviderOutreach).filter_by(opportunity_id=opp.id).all()


def _terminal(db: Session, opp: ExternalOpportunity, outreach: list[ProviderOutreach]) -> str | None:
    if opp.is_duplicate_of_internal:
        return "DUPLICATE"
    if opp.listing_status == "INACTIVE" or opp.room_availability == "UNAVAILABLE":
        return "UNAVAILABLE"  # source says it is gone (ZR-EXT-API-001 SR-10)
    if opp.status == "BLOCKED":
        return "CLOSED"
    if not registry.is_fallback_allowed(opp.source_id):
        return "SOURCE_BLOCKED"  # takedown / kill switch (T44)
    if any(o.outreach_status == "SUPPRESSED" for o in outreach):
        return "SUPPRESSED"
    if any(o.provider_response == "DECLINED" for o in outreach):
        return "DECLINED"
    return None


def derive_target(db: Session, opp: ExternalOpportunity, case: ExternalConversionCase) -> str:
    """The furthest state the evidence supports (a state name or a terminal)."""
    outreach = _outreaches(db, opp)
    terminal = _terminal(db, opp, outreach)
    if terminal:
        return terminal
    accepted = [o for o in outreach if o.provider_response == "ACCEPTED"]
    agreement_ok = (
        db.query(ProviderAgreement)
        .filter_by(case_id=case.id, status="EXECUTED", signature_verified=True)
        .first() is not None
    )
    # Ordered evidence for each step after DISCOVERED.
    steps = (
        ("RIGHTS_CLEARED", True),  # a blocked source already ended in a terminal above
        ("DEDUPED", True),         # a duplicate already ended in a terminal above
        ("PROVIDER_IDENTIFIED", bool(opp.provider_name or opp.provider_contact_encrypted)),
        ("OUTREACH_APPROVED", any(o.outreach_status not in ("FAILED", "SUPPRESSED") for o in outreach)),
        ("INVITED", any(o.outreach_sent_at is not None for o in outreach)),
        ("RESPONDED", bool(accepted)),
        ("TERMS_PROPOSED", any(o.acceptance_terms_version for o in accepted)),
        ("TERMS_ACCEPTED", any(o.acceptance_model and o.provider_contact_confirmed_at for o in accepted)),
        ("AGREEMENT_EXECUTED", agreement_ok),
        ("VERIFICATION_PENDING", opp.status in ("VERIFICATION_IN_PROGRESS", "INTERNALIZED_VERIFIED")
         or opp.verification_status != "NOT_VERIFIED_BY_ZOIKO_ROOMS"),
        ("PROVIDER_VERIFIED", opp.verification_status in _VERIFIED_STATUSES),
    )
    target = "DISCOVERED"
    for name, satisfied in steps:
        if not satisfied:
            break
        target = name
    return target


def ensure_case(db: Session, opp: ExternalOpportunity) -> ExternalConversionCase:
    case = db.query(ExternalConversionCase).filter_by(opportunity_id=opp.id).first()
    if case is None:
        case = ExternalConversionCase(
            opportunity_id=opp.id, market_code=opp.market_code, state="DISCOVERED",
            state_history=[{"to": "DISCOVERED", "at": datetime.now(timezone.utc).isoformat()}],
        )
        db.add(case)
        db.flush()
    return case


def sync_case(db: Session, opp: ExternalOpportunity, case: ExternalConversionCase | None = None) -> ExternalConversionCase:
    case = case or ensure_case(db, opp)
    if case.state in TERMINALS:
        return case
    target = derive_target(db, opp, case)
    now = datetime.now(timezone.utc).isoformat()

    if target in TERMINALS:
        # A takedown or decline ends the case, but never undoes a completed release.
        if case.state != "INTRODUCTION_RELEASED" and can_transition(case.state, target):
            case.state = target
            case.state_history = [*(case.state_history or []), {"to": target, "at": now}]
        return case

    # Only move forward, one chain step at a time, never beyond the ceiling.
    here, goal, ceiling = STATES.index(case.state), STATES.index(target), STATES.index(CEILING)
    for idx in range(here + 1, min(goal, ceiling) + 1):
        case.state = transition(case.state, STATES[idx])
        case.state_history = [*(case.state_history or []), {"to": case.state, "at": now}]
    db.flush()
    return case
