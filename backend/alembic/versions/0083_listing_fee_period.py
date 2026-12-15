"""Listing Fee: paid listing period, undelivered-payment deadline and fee waivers.

Revision ID: 0083_listing_fee_period
Revises: 0082_invite_response_claim
"""

from alembic import op
import sqlalchemy as sa

revision = "0083_listing_fee_period"
down_revision = "0082_invite_response_claim"
branch_labels = None
depends_on = None

_PAYMENT_COLUMNS = ("service_started_at", "expires_at", "recovery_deadline_at")


def upgrade() -> None:
    op.add_column("listing_fee_policies", sa.Column("duration_days", sa.Integer(), nullable=True))
    # Left NULL on existing payments: they never expire and are never auto-refunded.
    for name in _PAYMENT_COLUMNS:
        op.add_column("listing_fee_payments", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "listing_fee_waivers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("listing_id", sa.String(), sa.ForeignKey("listings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("duration_days", sa.Integer(), nullable=True),
        sa.Column("granted_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id"), nullable=False),
        sa.Column("service_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_listing_fee_waivers_listing_id", "listing_fee_waivers", ["listing_id"])


def downgrade() -> None:
    op.drop_table("listing_fee_waivers")
    for name in _PAYMENT_COLUMNS:
        op.drop_column("listing_fee_payments", name)
    op.drop_column("listing_fee_policies", "duration_days")
