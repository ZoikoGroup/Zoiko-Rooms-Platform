"""Provider certification, observation provenance and suppression timing (ZR-EXT-GATE-003)

Additive: four new tables, new nullable/defaulted columns on external_observations and
source_event_receipts. Nothing is dropped or rewritten.

Revision ID: 0077_provider_certification
Revises: 0076_provider_portal_sessions
Create Date: 2026-12-02 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0077_provider_certification"
down_revision: Union[str, None] = "0076_provider_portal_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "provider_certifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider_id", sa.String(100), nullable=False),
        sa.Column("legal_entity_id", sa.String(200), nullable=True),
        sa.Column("feed_id", sa.String(100), nullable=False),
        sa.Column("api_version", sa.String(60), nullable=True),
        sa.Column("market_code", sa.String(8), nullable=False),
        sa.Column("geographic_scope", sa.JSON(), nullable=False),
        sa.Column("capability_scope", sa.JSON(), nullable=False),
        sa.Column("permitted_unit_types", sa.JSON(), nullable=False),
        sa.Column("allowed_purposes", sa.JSON(), nullable=False),
        sa.Column("allowed_channels", sa.JSON(), nullable=False),
        sa.Column("display_surfaces", sa.JSON(), nullable=False),
        sa.Column("contract_version", sa.String(60), nullable=False, server_default=""),
        sa.Column("environment", sa.String(20), nullable=False, server_default="PRODUCTION"),
        sa.Column("rights_version", sa.String(60), nullable=True),
        sa.Column("rights_matrix", sa.JSON(), nullable=False),
        sa.Column("source_schema_version", sa.String(64), nullable=True),
        sa.Column("lifecycle_state", sa.String(24), nullable=False, server_default="PROSPECT"),
        sa.Column("suspended_from", sa.String(24), nullable=True),
        sa.Column("suspension_reason", sa.String(200), nullable=True),
        sa.Column("gate_results", sa.JSON(), nullable=False),
        sa.Column("dimension_scores", sa.JSON(), nullable=False),
        sa.Column("sample_counts", sa.JSON(), nullable=False),
        sa.Column("metrics_window_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metrics_window_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score_0_to_100", sa.Integer(), nullable=True),
        sa.Column("evidence_manifest_hash", sa.String(64), nullable=True),
        sa.Column("approved_scope", sa.JSON(), nullable=False),
        sa.Column("decision_class", sa.String(24), nullable=True),
        sa.Column("restricted_release_conditions", sa.Text(), nullable=True),
        sa.Column("decision_by", sa.String(120), nullable=True),
        sa.Column("decision_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cycle", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("provider_id", "feed_id", "market_code", "environment", "contract_version",
                            name="uq_provider_cert_tuple"),
    )
    op.create_index("ix_provider_certifications_provider_id", "provider_certifications", ["provider_id"])
    op.create_index("ix_provider_certifications_market_code", "provider_certifications", ["market_code"])
    op.create_index("ix_provider_certifications_lifecycle_state", "provider_certifications", ["lifecycle_state"])

    op.create_table(
        "certification_evidence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("certification_id", sa.Integer(), sa.ForeignKey("provider_certifications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cycle", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("code", sa.String(4), nullable=False),
        sa.Column("owner_role", sa.String(30), nullable=False),
        sa.Column("artifact_ref", sa.String(500), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("recorded_by", sa.String(120), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_certification_evidence_certification_id", "certification_evidence", ["certification_id"])

    op.create_table(
        "certification_signoffs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("certification_id", sa.Integer(), sa.ForeignKey("provider_certifications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cycle", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("signer_ref", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(10), nullable=False),
        sa.Column("reference", sa.String(200), nullable=False),
        sa.Column("manifest_hash", sa.String(64), nullable=True),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("certification_id", "cycle", "role", name="uq_cert_signoff_role"),
    )
    op.create_index("ix_certification_signoffs_certification_id", "certification_signoffs", ["certification_id"])

    op.create_table(
        "certification_receipts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("certification_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_certification_receipt_key"),
    )
    op.create_index("ix_certification_receipts_certification_id", "certification_receipts", ["certification_id"])

    # SS5.1 provenance on the immutable observation row.
    op.add_column("external_observations", sa.Column("source_environment", sa.String(20), nullable=False, server_default="UNKNOWN"))
    op.add_column("external_observations", sa.Column("schema_version", sa.String(64), nullable=True))
    op.add_column("external_observations", sa.Column("classification_state", sa.String(24), nullable=False, server_default="DISCOVERED_UNVERIFIED"))
    op.add_column("external_observations", sa.Column("ingest_job_id", sa.String(64), nullable=True))
    op.add_column("external_observations", sa.Column("legal_rights_version", sa.String(60), nullable=True))

    # SS7.1: distinct timestamps so event-to-suppress latency is measured from receipt, not from the source.
    op.add_column("source_event_receipts", sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("source_event_receipts", sa.Column("public_suppressed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("source_event_receipts", "public_suppressed_at")
    op.drop_column("source_event_receipts", "occurred_at")
    for col in ("legal_rights_version", "ingest_job_id", "classification_state", "schema_version", "source_environment"):
        op.drop_column("external_observations", col)
    op.drop_index("ix_certification_receipts_certification_id", table_name="certification_receipts")
    op.drop_table("certification_receipts")
    op.drop_index("ix_certification_signoffs_certification_id", table_name="certification_signoffs")
    op.drop_table("certification_signoffs")
    op.drop_index("ix_certification_evidence_certification_id", table_name="certification_evidence")
    op.drop_table("certification_evidence")
    op.drop_index("ix_provider_certifications_lifecycle_state", table_name="provider_certifications")
    op.drop_index("ix_provider_certifications_market_code", table_name="provider_certifications")
    op.drop_index("ix_provider_certifications_provider_id", table_name="provider_certifications")
    op.drop_table("provider_certifications")
