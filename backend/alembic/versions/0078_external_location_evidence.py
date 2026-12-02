"""Location evidence for external candidates (ZR-EXT-DQ-001 SS7.1)

Additive: one new insert-only table.

Revision ID: 0078_external_location_evidence
Revises: 0077_provider_certification
Create Date: 2026-12-02 13:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0078_external_location_evidence"
down_revision: Union[str, None] = "0077_provider_certification"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_location_evidence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("opportunity_id", sa.Integer(), sa.ForeignKey("external_opportunities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("result", sa.String(14), nullable=False),
        sa.Column("precision", sa.String(14), nullable=True),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("private_location_encrypted", sa.Text(), nullable=True),
        sa.Column("evidence_hash", sa.String(64), nullable=True),
        sa.Column("provider", sa.String(40), nullable=True),
        sa.Column("recorded_by", sa.String(120), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_external_location_evidence_opportunity_id", "external_location_evidence", ["opportunity_id"])
    op.create_index("ix_external_location_evidence_recorded_at", "external_location_evidence", ["recorded_at"])


def downgrade() -> None:
    op.drop_index("ix_external_location_evidence_recorded_at", table_name="external_location_evidence")
    op.drop_index("ix_external_location_evidence_opportunity_id", table_name="external_location_evidence")
    op.drop_table("external_location_evidence")
