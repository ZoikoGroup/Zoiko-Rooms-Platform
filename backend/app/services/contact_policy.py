"""Outreach channel decision (ZR-EXT-OC-002 SS4, SS5.1 DECIDE_CONTACT, Q03-Q15).

One place that says whether a provider may be contacted, with every reason and a receipt. It only adds
checks that the older eligibility code does not make; it never loosens one:

* the environment switches are on (``EXTERNAL_PROVIDER_OUTREACH_ENABLED``, and ``RENTCAST_OUTREACH_ENABLED`` for RentCast);
* the contact has a known origin (a listing office or listing agent the source named, or an agency partner feed);
* the subscriber class is known: a named person, a sole trader or an unknown contact is an INDIVIDUAL, who is not
  contacted unless the market's Legal Pack says so (``allow_individual_outreach``). Unknown means individual;
* the market documents its lawful basis and privacy notice, has an approved sender, and (when it needs one) a postal address;
* the message template is one Legal approved;
* one initial invitation per counterparty per window, and nothing for a suppressed contact (hash-matched across sources).

A contact that cannot be used at all (none stored, no email for an email channel, an owner's postal address only) is
CONTACT_UNRESOLVED, not "pending": nothing is sent and nothing is guessed (D02-02). Every decision is stored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_release import ContactDecision
from app.models.external_search import ExternalOpportunity, ProviderOutreach
from app.services.external_search_crypto import decrypt_contact
from app.services.market_legal_pack import active_pack
from app.services.provider_journey import contact_hash, is_suppressed
from app.services.source_licence import CONTACT_OUTREACH, evaluate_use
from app.services.source_rights_registry import registry

POLICY_VERSION = "ZR-EXT-OC-002.v1"
ALLOWED, BLOCKED, UNRESOLVED = "CONTACT_ALLOWED", "CONTACT_BLOCKED", "CONTACT_UNRESOLVED"
CORPORATE, INDIVIDUAL = "CORPORATE", "INDIVIDUAL"
# Reasons that mean "there is nobody lawful to write to", not "a rule said no".
_UNRESOLVED_REASONS = frozenset({"NO_CONTACT_ON_FILE", "NO_EMAIL_FOR_EMAIL_CHANNEL"})


@dataclass
class ContactDecisionResult:
    decision: str
    channel: str | None = None
    subscriber_class: str | None = None
    reasons: list[str] = field(default_factory=list)
    receipt_id: int | None = None

    @property
    def allowed(self) -> bool:
        return self.decision == ALLOWED


def subscriber_class(contact_kind: str | None, acquisition_mode: str | None) -> str:
    """CORPORATE only for an agency (a listing office, or an agency's own partner feed). A named listing agent, an
    owner, or anything unknown is treated as an INDIVIDUAL (UK PECR: unknown is individual)."""
    if contact_kind == "LISTING_OFFICE" or str(acquisition_mode or "").upper() == "PARTNER_FEED":
        return CORPORATE
    return INDIVIDUAL


def approved_template_versions() -> set[str]:
    return {v.strip() for v in str(settings.approved_outreach_template_versions or "").split(",") if v.strip()}


def _flags(source_id: str) -> list[str]:
    out: list[str] = []
    if not settings.external_provider_outreach_enabled:
        out.append("OUTREACH_SWITCH_OFF")
    if source_id == "rentcast" and not settings.rentcast_outreach_enabled:
        out.append("RENTCAST_OUTREACH_SWITCH_OFF")
    return out


def _cap_reached(db: Session, contact: str, *, exclude_opportunity_id: int | None, now: datetime) -> bool:
    """True when this counterparty already had its allowed number of invitations in the window, whichever
    source or listing they came through (so a second source cannot bypass the cap)."""
    cap = settings.external_outreach_contact_cap
    if cap <= 0:
        return False
    target = contact_hash(contact)
    if not target:
        return False
    since = now - timedelta(days=settings.external_outreach_cap_window_days)
    rows = db.execute(
        select(ProviderOutreach, ExternalOpportunity)
        .join(ExternalOpportunity, ExternalOpportunity.id == ProviderOutreach.opportunity_id)
        .where(ProviderOutreach.outreach_status.in_(("SENT", "RESPONDED", "EXPIRED")), ProviderOutreach.outreach_sent_at >= since)
        .limit(2000)
    ).all()
    from app.models.external_search import ExternalListingInvitation

    count = db.query(ExternalListingInvitation).filter(
        ExternalListingInvitation.contact_hash == target, ExternalListingInvitation.status == "SENT",
        ExternalListingInvitation.sent_at >= since,
    ).count()
    for po, other in rows:
        if other.id == exclude_opportunity_id:
            continue
        if contact_hash(decrypt_contact(other.provider_contact_encrypted)) == target:
            count += 1
    return count >= cap


def policy_reasons(
    db: Session,
    *,
    source_id: str,
    market: str | None,
    contact: str,
    contact_kind: str | None,
    template_version: str | None,
    channel: str | None = "EMAIL",
    exclude_opportunity_id: int | None = None,
    now: datetime | None = None,
) -> tuple[list[str], str]:
    """Every reason this contact may not be written to, plus the subscriber class."""
    now = now or datetime.now(timezone.utc)
    reasons = _flags(source_id)
    rule = registry.get(source_id)
    if not rule:
        reasons.append("SOURCE_NOT_ACTIVE")
        acquisition = None
    else:
        reasons += evaluate_use(rule, purpose=CONTACT_OUTREACH, market=market, now=now)
        acquisition = rule.get("acquisition_mode")
    klass = subscriber_class(contact_kind, acquisition)

    contact = (contact or "").strip()
    if not contact:
        reasons.append("NO_CONTACT_ON_FILE")
    elif channel == "EMAIL" and "@" not in contact:
        reasons.append("NO_EMAIL_FOR_EMAIL_CHANNEL")  # a phone number or a postal address is never emailed or guessed
    if contact and not (contact_kind in ("LISTING_OFFICE", "LISTING_AGENT") or str(acquisition or "").upper() == "PARTNER_FEED"):
        reasons.append("CONTACT_PROVENANCE_UNKNOWN")

    pack = active_pack(db, market)
    if pack is None or not pack.provider_outreach_enabled:
        reasons.append("MARKET_NOT_APPROVED_FOR_OUTREACH")
    else:
        if channel and channel not in (pack.permitted_outreach_channels or []):
            reasons.append("CHANNEL_NOT_PERMITTED_IN_MARKET")
        if klass == INDIVIDUAL and not pack.allow_individual_outreach:
            reasons.append("SUBSCRIBER_INDIVIDUAL_NOT_ALLOWED")
        if not (pack.lawful_basis_note or "").strip() or not (pack.privacy_notice_url or "").strip():
            reasons.append("LAWFUL_BASIS_NOT_DOCUMENTED")
        if not (pack.sender_legal_entity or "").strip():
            reasons.append("SENDER_NOT_APPROVED")
        if channel == "EMAIL" and str(pack.market_code).upper() == "US" and not (pack.sender_postal_address or "").strip():
            reasons.append("SENDER_POSTAL_ADDRESS_MISSING")  # CAN-SPAM

    if template_version not in approved_template_versions():
        reasons.append("TEMPLATE_NOT_APPROVED")

    if contact:
        h = contact_hash(contact)
        from app.models.external_search import ProviderSuppression
        from sqlalchemy import or_

        clauses = [ProviderSuppression.source_id == source_id]
        if h:
            clauses.append(ProviderSuppression.contact_hash == h)
        if db.scalar(select(ProviderSuppression.id).where(or_(*clauses)).limit(1)) is not None:
            reasons.append("SUPPRESSED")
        elif "@" in contact and _cap_reached(db, contact, exclude_opportunity_id=exclude_opportunity_id, now=now):
            reasons.append("FREQUENCY_CAP_REACHED")
    return list(dict.fromkeys(reasons)), klass


def _record(db: Session, result: ContactDecisionResult, *, opportunity_id: int | None, room_ref: str | None, now: datetime) -> None:
    row = ContactDecision(
        opportunity_id=opportunity_id, room_ref=room_ref, channel=result.channel, decision=result.decision,
        reasons=result.reasons, subscriber_class=result.subscriber_class, policy_version=POLICY_VERSION, decided_at=now,
    )
    db.add(row)
    db.flush()
    result.receipt_id = row.id


def _result(reasons: list[str], klass: str, channel: str | None) -> ContactDecisionResult:
    if not reasons:
        return ContactDecisionResult(ALLOWED, channel, klass, [])
    only_unresolved = bool(set(reasons) & _UNRESOLVED_REASONS)
    return ContactDecisionResult(UNRESOLVED if only_unresolved else BLOCKED, None, klass, reasons)


def decide_contact(
    db: Session, opp: ExternalOpportunity, *, template_version: str, channel: str = "EMAIL",
    record: bool = True, now: datetime | None = None,
) -> ContactDecisionResult:
    """DECIDE_CONTACT for a stored lead. Never raises; a blocked or unresolved decision is a normal answer."""
    now = now or datetime.now(timezone.utc)
    reasons, klass = policy_reasons(
        db, source_id=opp.source_id, market=opp.market_code, contact=decrypt_contact(opp.provider_contact_encrypted),
        contact_kind=opp.contact_kind, template_version=template_version, channel=channel,
        exclude_opportunity_id=opp.id, now=now,
    )
    if opp.status == "BLOCKED":
        reasons.append("OPPORTUNITY_BLOCKED")
    result = _result(list(dict.fromkeys(reasons)), klass, channel)
    if record:
        _record(db, result, opportunity_id=opp.id, room_ref=None, now=now)
    return result


def decide_contact_for_room(
    db: Session, *, source_id: str, external_id: str, market: str | None, contact: str, contact_kind: str | None,
    template_version: str, channel: str = "EMAIL", record: bool = True, now: datetime | None = None,
) -> ContactDecisionResult:
    """The same decision for a stored room that has no lead yet (the admin invitation path)."""
    now = now or datetime.now(timezone.utc)
    reasons, klass = policy_reasons(
        db, source_id=source_id, market=market, contact=contact, contact_kind=contact_kind,
        template_version=template_version, channel=channel, now=now,
    )
    result = _result(reasons, klass, channel)
    if record:
        _record(db, result, opportunity_id=None, room_ref=f"{source_id}:{external_id}"[:260], now=now)
    return result


def has_receipt_for(db: Session, opportunity_id: int) -> bool:
    return db.scalar(select(ContactDecision.id).where(
        ContactDecision.opportunity_id == opportunity_id, ContactDecision.decision == ALLOWED).limit(1)) is not None


__all__ = [
    "ALLOWED", "BLOCKED", "UNRESOLVED", "CORPORATE", "INDIVIDUAL", "POLICY_VERSION",
    "ContactDecisionResult", "decide_contact", "decide_contact_for_room", "has_receipt_for",
    "policy_reasons", "subscriber_class", "approved_template_versions", "is_suppressed",
]
