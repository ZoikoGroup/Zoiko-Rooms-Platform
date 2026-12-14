"""ZR-SEARCH-003 persistence: zero-match proof, conversion case, provider
agreement, renter disclosure permission and introduction release.

Additive tables only. No fee amounts or percentages live here: ZR-PARTNER-001
says they stay blank until a signed commercial approval exists, so a
fee_schedule_ref is only a pointer to an approved schedule.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class InternalSearchProof(Base):
    """Signed record that a complete internal search found zero rooms (D01)."""

    __tablename__ = "internal_search_proofs"

    id: Mapped[int] = mapped_column(primary_key=True)
    search_id: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="website")
    filter_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_version: Mapped[str] = mapped_column(String(40), nullable=False)
    eligible_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    signature: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExternalConversionCase(Base):
    __tablename__ = "external_conversion_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("external_opportunities.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    market_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    state: Mapped[str] = mapped_column(String(40), nullable=False, default="DISCOVERED", index=True)
    state_history: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class ProviderAgreement(Base):
    """An executed B2B agreement. Only a server-verified e-sign event may set
    ``signature_verified``; a checkbox or screenshot never does (ZR-PARTNER-001 SS9)."""

    __tablename__ = "provider_agreements"
    __table_args__ = (
        CheckConstraint("status IN ('DRAFT','EXECUTED','SUPERSEDED','EXPIRED','TERMINATED')", name="ck_pa_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("external_conversion_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    market_code: Mapped[str] = mapped_column(String(2), nullable=False)
    terms_version: Mapped[str] = mapped_column(String(40), nullable=False)
    signature_provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    envelope_ref: Mapped[str | None] = mapped_column(String(120), nullable=True, unique=True)
    signature_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="DRAFT")
    fee_schedule_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Immutable snapshot of the exact text sent for signature, and its hash.
    document_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    document_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # In-house simple e-signature evidence (typed name, intent, IP, agent, time, document hash).
    signed_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    signature_evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RenterDisclosurePermission(Base):
    """Specific, revocable renter permission to share named fields with one
    named provider for one purpose (D04, T28, T29)."""

    __tablename__ = "renter_disclosure_permissions"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("external_conversion_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    renter_user_id: Mapped[int] = mapped_column(
        ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    purpose: Mapped[str] = mapped_column(String(80), nullable=False)
    field_set: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    legal_basis: Mapped[str] = mapped_column(String(60), nullable=False, default="CONSENT")
    # The notice and policy the renter was shown / that applied when they agreed (ZR-EXT-OC-002 SS9.2).
    notice_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    policy_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IntroductionRelease(Base):
    """Append-only record of one scoped, single-use release (T30-T32)."""

    __tablename__ = "introduction_releases"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("external_conversion_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    permission_id: Mapped[int] = mapped_column(
        ForeignKey("renter_disclosure_permissions.id", ondelete="RESTRICT"), nullable=False
    )
    agreement_id: Mapped[int] = mapped_column(
        ForeignKey("provider_agreements.id", ondelete="RESTRICT"), nullable=False
    )
    recipient: Mapped[str] = mapped_column(String(120), nullable=False)
    allowed_fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    policy_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    released_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    # Set when the renter withdraws or authority/agreement ends; a revoked release can no longer be opened.
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set when the provider had already opened it before it was revoked: a recorded exposure (Q29).
    exposure_logged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ExternalDiscoveryJob(Base):
    """A server-requested external discovery run (ZR-EXT-API-001 SS9). Holds only coarse
    counts, never a provider contact or a renter identity."""

    __tablename__ = "external_discovery_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    search_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    market_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="QUEUED")  # COMPLETED | BLOCKED | FAILED
    blocked_reason: Mapped[str | None] = mapped_column(String(60), nullable=True)
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_counts: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    dropped_counts: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ContactDecision(Base):
    """One recorded outreach-channel decision (ZR-EXT-OC-002 SS5.1 DECIDE_CONTACT). Append-only: CONTACT_ALLOWED
    or CONTACT_BLOCKED with every reason and the policy version, so no message goes out without a receipt."""

    __tablename__ = "contact_decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int | None] = mapped_column(
        ForeignKey("external_opportunities.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # "source:external_id" for a stored room that has no lead yet (the admin invitation path).
    room_ref: Mapped[str | None] = mapped_column(String(260), nullable=True, index=True)
    channel: Mapped[str | None] = mapped_column(String(20), nullable=True)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)  # CONTACT_ALLOWED | CONTACT_BLOCKED | CONTACT_UNRESOLVED
    reasons: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    subscriber_class: Mapped[str | None] = mapped_column(String(20), nullable=True)  # CORPORATE | INDIVIDUAL
    policy_version: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class IntroductionReceipt(Base):
    """Append-only receipt for one introduction attempt (ZR-EXT-OC-002 SS11). Holds which gates passed (and a hash
    of that result), the field KEYS released (never values), and the delivery state. ``(case_id, idempotency_key)``
    is unique, so a repeated request returns this receipt instead of releasing twice."""

    __tablename__ = "introduction_receipts"
    __table_args__ = (UniqueConstraint("case_id", "idempotency_key", name="uq_intro_receipt_case_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("external_conversion_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    release_id: Mapped[int | None] = mapped_column(
        ForeignKey("introduction_releases.id", ondelete="SET NULL"), nullable=True, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False)
    gate_results: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    gate_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    field_keys: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # PENDING | DELIVERED | FAILED | CANCELLED | BLOCKED
    delivery_state: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    data_retention_rule: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PartnerEventOutbox(Base):
    """Transactional outbox (ZR-EXT-OC-002 SS11.1): the event is committed with the release, delivery happens after,
    and a worker retries what is still pending after re-checking every mutable gate. At-least-once, never blind."""

    __tablename__ = "partner_event_outbox"

    id: Mapped[int] = mapped_column(primary_key=True)
    aggregate_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)  # the IntroductionRelease id
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)  # INTRODUCTION_READY
    payload_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)  # the one-time token; wiped when done
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING", index=True)  # PENDING|DELIVERED|CANCELLED|FAILED
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(120), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
