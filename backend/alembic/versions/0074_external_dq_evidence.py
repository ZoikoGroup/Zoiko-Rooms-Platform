"""Immutable external observations and versioned availability assertions

Additive tables (ZR-EXT-DQ-001 SS5.1). ``external_observations`` is insert-only and holds a hash, never the raw
payload. ``external_availability_assertions`` is an append-only, versioned history per candidate.

Revision ID: 0074_external_dq_evidence
Revises: 0073_external_availability_ttl
Create Date: 2026-12-01 11:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0074_external_dq_evidence"
down_revision: Union[str, None] = "0073_external_availability_ttl"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.String(100), nullable=False),
        sa.Column("source_listing_id", sa.String(200), nullable=False),
        sa.Column("raw_hash", sa.String(64), nullable=False),
        sa.Column("source_status", sa.String(12), nullable=False, server_default="ACTIVE"),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("source_id", "source_listing_id", "raw_hash", name="uq_eobs_source_listing_hash"),
    )
    op.create_index("ix_external_observations_source_id", "external_observations", ["source_id"])
    op.create_index("ix_external_observations_source_listing_id", "external_observations", ["source_listing_id"])
    op.create_table(
        "external_availability_assertions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("opportunity_id", sa.Integer(), sa.ForeignKey("external_opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("conflict_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("opportunity_id", "version", name="uq_eaa_opportunity_version"),
    )
    op.create_index("ix_external_availability_assertions_opportunity_id", "external_availability_assertions", ["opportunity_id"])


def downgrade() -> None:
    op.drop_index("ix_external_availability_assertions_opportunity_id", table_name="external_availability_assertions")
    op.drop_table("external_availability_assertions")
    op.drop_index("ix_external_observations_source_listing_id", table_name="external_observations")
    op.drop_index("ix_external_observations_source_id", table_name="external_observations")
    op.drop_table("external_observations")
