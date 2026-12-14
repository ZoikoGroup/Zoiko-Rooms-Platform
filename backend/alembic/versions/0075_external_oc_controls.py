"""ZR-EXT-OC-002 controls: contact decisions, introduction receipts, outbox, scope columns

Additive only: three new tables and nullable / defaulted columns.

Revision ID: 0075_external_oc_controls
Revises: 0074_external_dq_evidence
Create Date: 2026-12-01 14:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0075_external_oc_controls"
down_revision: Union[str, None] = "0074_external_dq_evidence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("external_opportunities", sa.Column("contact_kind", sa.String(20), nullable=True))
    op.add_column("external_market_legal_pack", sa.Column("allow_individual_outreach", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("external_market_legal_pack", sa.Column("sender_postal_address", sa.Text(), nullable=False, server_default=""))
    op.add_column("renter_disclosure_permissions", sa.Column("notice_version", sa.String(40), nullable=True))
    op.add_column("renter_disclosure_permissions", sa.Column("policy_version", sa.String(40), nullable=True))
    op.add_column("introduction_releases", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("introduction_releases", sa.Column("exposure_logged_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "contact_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("opportunity_id", sa.Integer(), sa.ForeignKey("external_opportunities.id", ondelete="CASCADE"), nullable=True),
        sa.Column("room_ref", sa.String(260), nullable=True),
        sa.Column("channel", sa.String(20), nullable=True),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("subscriber_class", sa.String(20), nullable=True),
        sa.Column("policy_version", sa.String(60), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_contact_decisions_opportunity_id", "contact_decisions", ["opportunity_id"])
    op.create_index("ix_contact_decisions_room_ref", "contact_decisions", ["room_ref"])
    op.create_table(
        "introduction_receipts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("external_conversion_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("release_id", sa.Integer(), sa.ForeignKey("introduction_releases.id", ondelete="SET NULL"), nullable=True),
        sa.Column("idempotency_key", sa.String(80), nullable=False),
        sa.Column("gate_results", sa.JSON(), nullable=False),
        sa.Column("gate_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("field_keys", sa.JSON(), nullable=False),
        sa.Column("delivery_state", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("data_retention_rule", sa.String(80), nullable=False, server_default=""),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("case_id", "idempotency_key", name="uq_intro_receipt_case_key"),
    )
    op.create_index("ix_introduction_receipts_case_id", "introduction_receipts", ["case_id"])
    op.create_index("ix_introduction_receipts_release_id", "introduction_receipts", ["release_id"])
    op.create_table(
        "partner_event_outbox",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("aggregate_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("payload_encrypted", sa.Text(), nullable=True),
        sa.Column("state", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(120), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_partner_event_outbox_aggregate_id", "partner_event_outbox", ["aggregate_id"])
    op.create_index("ix_partner_event_outbox_state", "partner_event_outbox", ["state"])


def downgrade() -> None:
    op.drop_table("partner_event_outbox")
    op.drop_table("introduction_receipts")
    op.drop_table("contact_decisions")
    op.drop_column("introduction_releases", "exposure_logged_at")
    op.drop_column("introduction_releases", "revoked_at")
    op.drop_column("renter_disclosure_permissions", "policy_version")
    op.drop_column("renter_disclosure_permissions", "notice_version")
    op.drop_column("external_market_legal_pack", "sender_postal_address")
    op.drop_column("external_market_legal_pack", "allow_individual_outreach")
    op.drop_column("external_opportunities", "contact_kind")
