"""Outcome of a customer's interest when the room's advertiser could not be reached

Additive table. When an admin marks an interested customer's room "cannot be reached", one row records it (a hash of
the customer's email, the stable room key, who decided and when) so the customer is told once, with ways forward.

Revision ID: 0072_external_interest_outcomes
Revises: 0071_external_pending_interests
Create Date: 2026-11-30 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0072_external_interest_outcomes"
down_revision: Union[str, None] = "0071_external_pending_interests"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_interest_outcomes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("room_key", sa.String(80), nullable=False),
        sa.Column("email_hash", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False, server_default="UNREACHABLE"),
        sa.Column("area", sa.String(200), nullable=False, server_default=""),
        sa.Column("room_type", sa.String(80), nullable=False, server_default=""),
        sa.Column("decided_by_admin_id", sa.Integer(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notify_status", sa.String(20), nullable=False, server_default="SENT"),
        sa.UniqueConstraint("room_key", "email_hash", name="uq_eio_room_customer"),
    )
    op.create_index("ix_external_interest_outcomes_room_key", "external_interest_outcomes", ["room_key"])
    op.create_index("ix_external_interest_outcomes_email_hash", "external_interest_outcomes", ["email_hash"])


def downgrade() -> None:
    op.drop_index("ix_external_interest_outcomes_email_hash", table_name="external_interest_outcomes")
    op.drop_index("ix_external_interest_outcomes_room_key", table_name="external_interest_outcomes")
    op.drop_table("external_interest_outcomes")
