"""Receipts, outbox delivery and late re-checks for introductions (ZR-EXT-OC-002 SS9.2, SS11, Q28-Q38).

* ``gate_results`` turns release-gate failures into the five document gates (G0 source rights, G1 contact,
  G2 authority, G3 agreement, G4 renter authorization, G5 just-in-time) and a hash of that result.
* ``recheck`` re-evaluates every gate that can change after release (permission, agreement, authority, suppression,
  source rights, availability). It runs at delivery and again at retrieval, so a cached "allow" never outlives
  a revocation, an expired agreement or a rented room.
* ``enqueue`` writes the receipt and the outbox event in the same transaction as the release. ``deliver`` and
  ``process_outbox`` send afterwards, at-least-once: a timeout leaves the event pending for a re-checked retry,
  never a blind duplicate (the idempotency key and ``used_at`` make the receiver side single-use).
* ``record_withdrawal`` closes releases when a renter withdraws or authority ends, and records the exposure when the
  provider had already opened one.

The token is the only secret here; it is stored encrypted in the outbox, wiped once delivery is settled, and the
receipt holds field KEYS only, never renter values.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.field_encryption import decrypt_text, encrypt_text
from app.models.external_release import (
    ExternalConversionCase, IntroductionReceipt, IntroductionRelease, PartnerEventOutbox,
    ProviderAgreement, RenterDisclosurePermission,
)
from app.models.external_search import ExternalOpportunity, ProviderSuppression
from app.services.external_candidate_gate import room_still_available, source_may_release
from app.services.market_legal_pack import contact_release_allowed
from app.services.release_delivery import DeliveryFailed, deliver_release_token
from app.services.source_rights_registry import registry

VERIFIED_PROVIDER = "VERIFIED_AUTHORITY"
EVENT_READY = "INTRODUCTION_READY"
MAX_ATTEMPTS = 5
# Placeholder until each market's country pack states its retention period (SS13: no universal duration invented here).
RETENTION_RULE = "country-pack-defined"

GATE_OF = {
    "SOURCE_RIGHTS_INVALID": "G0", "MARKET_NOT_APPROVED": "G0", "CROSS_REGION_TRANSFER_BLOCKED": "G0",
    "SUPPRESSED_OR_REVOKED": "G1", "PROVIDER_SUSPENDED": "G1",
    "PROVIDER_NOT_VERIFIED": "G2", "SUBLET_PERMISSION_REVOKED": "G2",
    "AGREEMENT_NOT_EXECUTED": "G3", "AGREEMENT_SIGNATURE_UNVERIFIED": "G3",
    "RENTER_PERMISSION_MISSING": "G4", "FIELD_NOT_PERMITTED": "G4", "FORBIDDEN_FIELD": "G4",
    "NO_FIELDS_REQUESTED": "G4", "SCOPE_MISMATCH": "G4", "PROVIDER_MISMATCH": "G4",
    "ROOM_UNAVAILABLE_OR_STALE": "G5", "CASE_NOT_AUTHORIZED": "G5", "FRAUD_FLAG": "G5",
    "RELEASE_REVOKED": "G4", "PERMISSION_EXPIRED": "G4", "FEATURE_OFF": "G5",
}
GATES = ("G0", "G1", "G2", "G3", "G4", "G5")


def gate_results(reasons: list[str]) -> dict[str, bool]:
    """Every gate true unless one of its reasons is present. Unknown reasons count against G5 (fail closed)."""
    failed = {GATE_OF.get(r, "G5") for r in reasons}
    return {g: g not in failed for g in GATES}


def gate_hash(results: dict[str, bool]) -> str:
    return hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()


def _aware(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


def recheck(db: Session, release: IntroductionRelease, *, now: datetime | None = None) -> list[str]:
    """Reasons this release may no longer be delivered or opened right now. Empty = still allowed."""
    now = now or datetime.now(timezone.utc)
    reasons: list[str] = []
    if release.revoked_at is not None:
        reasons.append("RELEASE_REVOKED")
    perm = db.get(RenterDisclosurePermission, release.permission_id)
    agreement = db.get(ProviderAgreement, release.agreement_id)
    case = db.get(ExternalConversionCase, release.case_id)
    opp = db.get(ExternalOpportunity, case.opportunity_id) if case else None
    if perm is None or perm.revoked_at is not None:
        reasons.append("RENTER_PERMISSION_MISSING")
    elif perm.expires_at is not None and _aware(perm.expires_at) <= now:
        reasons.append("PERMISSION_EXPIRED")
    if agreement is None or agreement.status != "EXECUTED" or not agreement.signature_verified or (
        agreement.effective_until is not None and _aware(agreement.effective_until) <= now
    ):
        reasons.append("AGREEMENT_NOT_EXECUTED")
    if opp is None:
        reasons.append("PROVIDER_SUSPENDED")
        return list(dict.fromkeys(reasons))
    if opp.status == "BLOCKED":
        reasons.append("PROVIDER_SUSPENDED")
    if opp.verification_status != VERIFIED_PROVIDER:
        reasons.append("PROVIDER_NOT_VERIFIED")  # authority revoked or never verified: the release must not go out
    if db.query(ProviderSuppression).filter_by(source_id=opp.source_id).first() is not None:
        reasons.append("SUPPRESSED_OR_REVOKED")
    if not (registry.is_fallback_allowed(opp.source_id) and source_may_release(opp.source_id, now)):
        reasons.append("SOURCE_RIGHTS_INVALID")
    if not contact_release_allowed(db, case.market_code or opp.market_code):
        reasons.append("MARKET_NOT_APPROVED")
    if not room_still_available(opp, now):
        reasons.append("ROOM_UNAVAILABLE_OR_STALE")
    return list(dict.fromkeys(reasons))


def enqueue(
    db: Session, *, case: ExternalConversionCase, release_id: int, token: str, idempotency_key: str,
    field_keys: list[str], results: dict[str, bool],
) -> tuple[IntroductionReceipt, PartnerEventOutbox]:
    """The receipt and the outbox event, flushed with the release so all three commit or roll back together."""
    receipt = IntroductionReceipt(
        case_id=case.id, release_id=release_id, idempotency_key=idempotency_key, gate_results=results,
        gate_hash=gate_hash(results), field_keys=sorted(field_keys), delivery_state="PENDING",
        data_retention_rule=RETENTION_RULE,
    )
    event = PartnerEventOutbox(
        aggregate_id=release_id, event_type=EVENT_READY, payload_encrypted=encrypt_text(token), state="PENDING"
    )
    db.add_all([receipt, event])
    db.flush()
    return receipt, event


def _settle(receipt: IntroductionReceipt | None, event: PartnerEventOutbox, state: str, now: datetime) -> None:
    event.state = state
    event.processed_at = now
    event.payload_encrypted = None  # the token is no longer needed once delivery is settled
    if receipt is not None:
        receipt.delivery_state = state
        if state == "DELIVERED":
            receipt.delivered_at = now


def cancel(db: Session, release: IntroductionRelease, event: PartnerEventOutbox | None, reason: str, now: datetime) -> None:
    """Withdraw a release that must not go out: the token can no longer be opened and the receipt says why."""
    release.revoked_at = now
    release.expires_at = now
    receipt = db.query(IntroductionReceipt).filter_by(release_id=release.id).first()
    if event is not None:
        event.last_error = reason[:120]
        _settle(receipt, event, "CANCELLED", now)
    elif receipt is not None:
        receipt.delivery_state = "CANCELLED"


def deliver(db: Session, event: PartnerEventOutbox, *, now: datetime | None = None) -> str:
    """Re-check, then send one outbox event. Returns DELIVERED, CANCELLED, PENDING (will retry) or FAILED."""
    now = now or datetime.now(timezone.utc)
    if event.state != "PENDING":
        return event.state
    release = db.get(IntroductionRelease, event.aggregate_id)
    receipt = db.query(IntroductionReceipt).filter_by(release_id=event.aggregate_id).first()
    blockers = recheck(db, release, now=now)
    if blockers:
        cancel(db, release, event, ",".join(blockers), now)
        return "CANCELLED"
    case = db.get(ExternalConversionCase, release.case_id)
    opp = db.get(ExternalOpportunity, case.opportunity_id)
    agreement = db.get(ProviderAgreement, release.agreement_id)
    event.attempt_count += 1
    try:
        deliver_release_token(opp, agreement, decrypt_text(event.payload_encrypted))
    except DeliveryFailed as exc:
        event.last_error = str(exc)[:120]
        if "no email" in str(exc) or event.attempt_count >= MAX_ATTEMPTS:
            cancel(db, release, event, str(exc), now)
            if receipt is not None:
                receipt.delivery_state = "FAILED"
            event.state = "FAILED"
            return "FAILED"
        return "PENDING"  # a transient failure: kept for a re-checked retry; not "unsent", not retried blindly
    _settle(receipt, event, "DELIVERED", now)
    return "DELIVERED"


def process_outbox(db: Session, *, limit: int = 100, now: datetime | None = None) -> dict[str, int]:
    """The worker: settle every pending introduction event. Safe to run repeatedly and concurrently with sends."""
    counts: dict[str, int] = {}
    events = db.scalars(
        select(PartnerEventOutbox).where(PartnerEventOutbox.state == "PENDING").order_by(PartnerEventOutbox.id).limit(limit)
    ).all()
    for event in events:
        with db.begin_nested():
            outcome = deliver(db, event, now=now)
        counts[outcome] = counts.get(outcome, 0) + 1
    db.commit()
    return counts


def record_withdrawal(db: Session, permission: RenterDisclosurePermission, *, now: datetime | None = None) -> dict[str, int]:
    """The renter withdrew (or authority ended). Every release under this permission is closed. A release the
    provider had already opened is logged as an exposure (Q29): later sharing stops, the earlier disclosure is on record."""
    now = now or datetime.now(timezone.utc)
    closed = exposed = 0
    for release in db.query(IntroductionRelease).filter_by(permission_id=permission.id):
        if release.revoked_at is None:
            release.revoked_at = now
            if release.used_at is None:
                release.expires_at = now
                event = db.query(PartnerEventOutbox).filter_by(aggregate_id=release.id, state="PENDING").first()
                cancel(db, release, event, "RENTER_WITHDREW", now)
            closed += 1
        if release.used_at is not None and release.exposure_logged_at is None:
            release.exposure_logged_at = now
            exposed += 1
    db.flush()
    return {"closed": closed, "exposed": exposed}


def revoke_authority(db: Session, opp: ExternalOpportunity, *, reason: str = "AUTHORITY_REVOKED", now: datetime | None = None) -> int:
    """The provider's mandate ended or a dispute holds (ZR-EXT-OC-002 SS7 AUTHORITY_REVOKED). Verification is withdrawn
    and every pending release for this lead is cancelled; opened ones are logged as exposures. Returns releases closed."""
    now = now or datetime.now(timezone.utc)
    opp.verification_status = "NOT_VERIFIED_BY_ZOIKO_ROOMS"
    closed = 0
    for case in db.query(ExternalConversionCase).filter_by(opportunity_id=opp.id):
        for release in db.query(IntroductionRelease).filter_by(case_id=case.id):
            if release.revoked_at is None:
                event = db.query(PartnerEventOutbox).filter_by(aggregate_id=release.id, state="PENDING").first()
                cancel(db, release, event, reason, now)
                closed += 1
            if release.used_at is not None and release.exposure_logged_at is None:
                release.exposure_logged_at = now
    db.flush()
    return closed


def provider_stage(opp: ExternalOpportunity, agreement: ProviderAgreement | None, *, revoked: bool = False) -> str:
    """The provider's position on the SS7 ladder, derived from what is stored (never set by hand)."""
    if revoked:
        return "REVOKED"
    if opp.verification_status == VERIFIED_PROVIDER:
        return "VERIFIED"
    if opp.verification_status == "VERIFICATION_IN_PROGRESS":
        return "AUTHORITY_REVIEW"
    if opp.verification_status == "VERIFIED_IDENTITY":
        return "ID_CHECK"
    if opp.status == "PROVIDER_ACCEPTED" or (agreement is not None and agreement.status == "EXECUTED"):
        return "CLAIMED"
    return "INVITED"
