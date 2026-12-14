"""External discovery jobs; remove the inert non-doc web-search registry rows

Additive table. The data step only deletes rows that were registered for review and never
approved: Brave, Parallel and TinyFish are not named in ZR-SEARCH-003, ZR-PARTNER-001 or
ZR-EXT-API-001, so their rows are removed. An approved or active row is never deleted.

Revision ID: 0067_external_discovery_jobs
Revises: 0066_external_source_evidence
Create Date: 2026-11-27 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0067_external_discovery_jobs"
down_revision: Union[str, None] = "0066_external_source_evidence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_discovery_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("idempotency_key", sa.String(80), nullable=False, unique=True),
        sa.Column("search_id", sa.String(40), nullable=False),
        sa.Column("market_code", sa.String(2), nullable=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("blocked_reason", sa.String(60), nullable=True),
        sa.Column("candidate_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_counts", sa.JSON(), nullable=True),
        sa.Column("dropped_counts", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_external_discovery_jobs_search_id", "external_discovery_jobs", ["search_id"])
    op.execute(
        "DELETE FROM source_right_registry WHERE source_id IN ('brave_web','parallel_web','tinyfish_web') "
        "AND status = 'REVIEW' AND legal_approved = false AND security_approved = false"
    )


def downgrade() -> None:
    op.drop_index("ix_external_discovery_jobs_search_id", table_name="external_discovery_jobs")
    op.drop_table("external_discovery_jobs")
    # The removed review-only rows are not restored: they were never approved or used.
