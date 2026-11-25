"""ZR-SEARCH-003 persistence: zero-match proof, conversion case, provider
agreement, renter disclosure permission and introduction release.

Additive tables only. No fee amounts or percentages live here: ZR-PARTNER-001
says they stay blank until a signed commercial approval exists, so a
fee_schedule_ref is only a pointer to an approved schedule.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text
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
