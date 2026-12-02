"""One-time provider invitation exchange

Additive: one new table. The emailed provider link is exchanged once for a session token; only hashes are stored.

Revision ID: 0076_provider_portal_sessions
Revises: 0075_external_oc_controls
Create Date: 2026-12-01 16:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0076_provider_portal_sessions"
down_revision: Union[str, None] = "0075_external_oc_controls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "provider_portal_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("outreach_id", sa.Integer(), sa.ForeignKey("provider_outreach.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invite_hash", sa.String(64), nullable=False),
        sa.Column("session_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("invite_hash", name="uq_pps_invite_hash"),
        sa.UniqueConstraint("session_hash", name="uq_pps_session_hash"),
    )
    op.create_index("ix_provider_portal_sessions_outreach_id", "provider_portal_sessions", ["outreach_id"])


def downgrade() -> None:
    op.drop_index("ix_provider_portal_sessions_outreach_id", table_name="provider_portal_sessions")
    op.drop_table("provider_portal_sessions")
