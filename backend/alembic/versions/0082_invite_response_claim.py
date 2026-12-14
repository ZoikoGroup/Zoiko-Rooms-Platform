"""Listing invitations: the provider's reply, the draft listing they claimed, and the live notice

Additive: three nullable columns on external_listing_invitations.

Revision ID: 0082_invite_response_claim
Revises: 0082_merge_mobile_phase_2
Create Date: 2026-12-09 17:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0082_invite_response_claim"
down_revision: Union[str, None] = "0082_merge_mobile_phase_2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("external_listing_invitations", sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("external_listing_invitations", sa.Column("listing_id", sa.String(20), nullable=True))
    op.add_column("external_listing_invitations", sa.Column("live_notified_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_external_listing_invitations_listing_id", "external_listing_invitations", ["listing_id"])


def downgrade() -> None:
    op.drop_index("ix_external_listing_invitations_listing_id", table_name="external_listing_invitations")
    op.drop_column("external_listing_invitations", "live_notified_at")
    op.drop_column("external_listing_invitations", "listing_id")
    op.drop_column("external_listing_invitations", "responded_at")
