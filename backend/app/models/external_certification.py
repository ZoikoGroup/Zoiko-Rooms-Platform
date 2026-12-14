"""Provider certification records (ZR-EXT-GATE-003 SS2, SS3, SS17, SS19.2).

Three tables:

* ``ProviderCertification``: one row per certified tuple (provider, feed, API version, market,
  geography, unit types, purposes, environment, contract version). Certification is not transferable.
* ``CertificationEvidence``: the E01-E11 evidence manifest. Insert-only; a re-submission is a new row.
* ``CertificationSignoff``: one signature per required role per certification cycle, bound to the
  evidence manifest hash it was given against.
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProviderCertification(Base):
    __tablename__ = "provider_certifications"
    __table_args__ = (
        UniqueConstraint("provider_id", "feed_id", "market_code", "environment", "contract_version",
                         name="uq_provider_cert_tuple"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)  # the source_id
    legal_entity_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    feed_id: Mapped[str] = mapped_column(String(100), nullable=False)
    api_version: Mapped[str | None] = mapped_column(String(60), nullable=True)
    market_code: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    geographic_scope: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    capability_scope: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # capabilities requested
    permitted_unit_types: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    allowed_purposes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    allowed_channels: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    display_surfaces: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    contract_version: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    environment: Mapped[str] = mapped_column(String(20), nullable=False, default="PRODUCTION")
    rights_version: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # {CAPABILITY: {"allowed": bool|None, "contract_text": str, "counsel_interpretation": str}} (SS4.2)
    rights_matrix: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    source_schema_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lifecycle_state: Mapped[str] = mapped_column(String(24), nullable=False, default="PROSPECT", index=True)
    suspended_from: Mapped[str | None] = mapped_column(String(24), nullable=True)
    suspension_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    gate_results: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # {G00..G09: PASS|FAIL|UNKNOWN|NOT_APPLICABLE}
    dimension_scores: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # SS13, each 0-100
    sample_counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    metrics_window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metrics_window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score_0_to_100: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_manifest_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_scope: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # capabilities the CTO approved
    decision_class: Mapped[str | None] = mapped_column(String(24), nullable=True)  # SS15.1
    restricted_release_conditions: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decision_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cycle: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # bumps on every recertification
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # optimistic lock / etag
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class CertificationEvidence(Base):
    __tablename__ = "certification_evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    certification_id: Mapped[int] = mapped_column(
        ForeignKey("provider_certifications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cycle: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    code: Mapped[str] = mapped_column(String(4), nullable=False)  # E01..E11
    owner_role: Mapped[str] = mapped_column(String(30), nullable=False)
    artifact_ref: Mapped[str] = mapped_column(String(500), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_by: Mapped[str] = mapped_column(String(120), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class CertificationSignoff(Base):
    __tablename__ = "certification_signoffs"
    __table_args__ = (UniqueConstraint("certification_id", "cycle", "role", name="uq_cert_signoff_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    certification_id: Mapped[int] = mapped_column(
        ForeignKey("provider_certifications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cycle: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    role: Mapped[str] = mapped_column(String(30), nullable=False)
    signer_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(10), nullable=False)  # APPROVE | REJECT
    reference: Mapped[str] = mapped_column(String(200), nullable=False)
    manifest_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class CertificationReceipt(Base):
    """Immutable receipt of one write to the certification API (SS19.1). The idempotency key makes a replay
    return the first result instead of acting twice; a key reused with a different request is refused."""

    __tablename__ = "certification_receipts"

    id: Mapped[int] = mapped_column(primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    certification_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
