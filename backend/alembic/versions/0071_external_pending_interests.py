"""Pending interest of a visitor who is not signed in yet

Additive table. A visitor who clicks "interested" on an external room before having an account leaves an email
and phone (encrypted, with a notice). The row is linked to their account when they sign up and is wiped then, or
when it expires.

Revision ID: 0071_external_pending_interests
Revises: 0070_external_listing_invites
Create Date: 2026-11-29 18:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0071_external_pending_interests"
down_revision: Union[str, None] = "0070_external_listing_invites"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_pending_interests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email_hash", sa.String(64), nullable=False),
        sa.Column("card_ref", sa.String(16), nullable=False, server_default=""),
        sa.Column("secret_hash", sa.String(64), nullable=True),
        sa.Column("email_encrypted", sa.Text(), nullable=True),
        sa.Column("phone_encrypted", sa.Text(), nullable=True),
        sa.Column("payload_encrypted", sa.Text(), nullable=True),
        sa.Column("area", sa.String(200), nullable=False, server_default=""),
        sa.Column("notice_version", sa.String(40), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("email_hash", "card_ref", name="uq_epi_email_card"),
    )
    op.create_index("ix_external_pending_interests_email_hash", "external_pending_interests", ["email_hash"])
    op.create_index("ix_external_pending_interests_expires_at", "external_pending_interests", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_external_pending_interests_expires_at", table_name="external_pending_interests")
    op.drop_index("ix_external_pending_interests_email_hash", table_name="external_pending_interests")
    op.drop_table("external_pending_interests")
