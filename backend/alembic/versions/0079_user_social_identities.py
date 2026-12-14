"""Sign in with Google: provider identities linked to users

Additive: one new table.

Revision ID: 0079_user_social_identities
Revises: 0078_external_location_evidence
Create Date: 2026-12-02 15:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0079_user_social_identities"
down_revision: Union[str, None] = "0078_external_location_evidence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_social_identities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("email_at_link", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("provider", "subject", name="uq_social_provider_subject"),
    )
    op.create_index("ix_user_social_identities_user_id", "user_social_identities", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_user_social_identities_user_id", table_name="user_social_identities")
    op.drop_table("user_social_identities")
