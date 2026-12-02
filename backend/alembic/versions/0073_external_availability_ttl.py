"""When a provider last confirmed a room available

Additive nullable column (ZR-EXT-DQ-001 SS8.1). A provider's "available" confirmation expires after a short
time; this is the timestamp that expiry counts from. Existing rows stay NULL = not confirmed.

Revision ID: 0073_external_availability_ttl
Revises: 0072_external_interest_outcomes
Create Date: 2026-12-01 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0073_external_availability_ttl"
down_revision: Union[str, None] = "0072_external_interest_outcomes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "external_opportunities",
        sa.Column("availability_confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("external_opportunities", "availability_confirmed_at")
