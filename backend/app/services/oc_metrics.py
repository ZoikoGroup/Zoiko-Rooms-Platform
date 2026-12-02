"""Document 02 operating measures and the read-only operations view (ZR-EXT-OC-002 SS12, SS14).

Counts only; nothing here returns a contact, a renter value or a way to override a decision. There is no "force
allow": the only way past a blocked decision is for the underlying evidence to change.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.external_release import (
    ContactDecision, IntroductionReceipt, IntroductionRelease, PartnerEventOutbox, ProviderAgreement,
    RenterDisclosurePermission,
)
from app.models.external_search import ProviderOutreach, ProviderSuppression


def _aware(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


def metrics(db: Session, *, days: int = 30, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=days)

    releases = db.scalars(select(IntroductionRelease)).all()
    unauthorized = 0
    for rel in releases:
        perm = db.get(RenterDisclosurePermission, rel.permission_id)
        agr = db.get(ProviderAgreement, rel.agreement_id)
        # A release is "authorized" only if its permission names the same provider as its agreement, was not
        # withdrawn before the release was made, and every released field was in the permission's field set.
        ok = (
            perm is not None and agr is not None and perm.provider_ref == agr.provider_ref
            and (perm.revoked_at is None or _aware(perm.revoked_at) >= _aware(rel.released_at))
            and set(rel.allowed_fields or []) <= set(perm.field_set or [])
        )
        if not ok:
            unauthorized += 1

    sent = db.scalars(select(ProviderOutreach).where(
        ProviderOutreach.outreach_status.in_(("SENT", "DELIVERED", "EXPIRED")),
        ProviderOutreach.outreach_sent_at >= since)).all()
    with_receipt = sum(
        1 for po in sent
        if db.scalar(select(ContactDecision.id).where(
            ContactDecision.opportunity_id == po.opportunity_id, ContactDecision.decision == "CONTACT_ALLOWED").limit(1))
    )
    per_case_key = Counter((r.case_id, r.permission_id) for r in releases if r.revoked_at is None)
    reasons: Counter = Counter()
    decisions: Counter = Counter()
    for d in db.scalars(select(ContactDecision).where(ContactDecision.decided_at >= since)):
        decisions[d.decision] += 1
        reasons.update(d.reasons or [])
    return {
        "window_days": days,
        "unauthorized_disclosures": unauthorized,                       # target 0
        "outbound_without_decision_receipt": len(sent) - with_receipt,  # target 0
        "outbound_total": len(sent),
        "duplicate_active_introductions": sum(1 for n in per_case_key.values() if n > 1),
        "exposures_recorded": sum(1 for r in releases if r.exposure_logged_at is not None),
        "contact_decisions": dict(decisions),
        "blocked_reasons": dict(reasons.most_common()),
        "outbox": dict(db.execute(select(PartnerEventOutbox.state, func.count()).group_by(PartnerEventOutbox.state)).all()),
        "receipts_by_state": dict(db.execute(
            select(IntroductionReceipt.delivery_state, func.count()).group_by(IntroductionReceipt.delivery_state)).all()),
        "suppressed_contacts": db.scalar(select(func.count()).select_from(ProviderSuppression)) or 0,
    }
