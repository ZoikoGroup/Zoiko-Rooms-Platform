"""Admin-sent list-your-room invitations for external rooms

Additive table. Records each invitation an admin sent for a cached external room (who, when, a hash of the
contact, the non-identifying words the invitation page shows) so a provider is not invited twice in the
period and an opt-out can be matched.

Revision ID: 0070_external_listing_invites
Revises: 0069_external_owner_records
Create Date: 2026-11-29 15:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0070_external_listing_invites"
down_revision: Union[str, None] = "0069_external_owner_records"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_listing_invitations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.String(100), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("contact_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="SENT"),
        sa.Column("template_version", sa.String(40), nullable=False, server_default=""),
        sa.Column("area", sa.String(200), nullable=False, server_default=""),
        sa.Column("room_type", sa.String(80), nullable=False, server_default=""),
        sa.Column("rent_text", sa.String(80), nullable=False, server_default=""),
        sa.Column("sender_entity", sa.String(200), nullable=False, server_default=""),
        sa.Column("privacy_url", sa.String(300), nullable=False, server_default=""),
        sa.Column("sent_by_admin_id", sa.Integer(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opted_out_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_external_listing_invitations_source_id", "external_listing_invitations", ["source_id"])
    op.create_index("ix_external_listing_invitations_contact_hash", "external_listing_invitations", ["contact_hash"])


def downgrade() -> None:
    op.drop_index("ix_external_listing_invitations_contact_hash", table_name="external_listing_invitations")
    op.drop_index("ix_external_listing_invitations_source_id", table_name="external_listing_invitations")
    op.drop_table("external_listing_invitations")
