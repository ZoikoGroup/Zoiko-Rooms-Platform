"""Listing Fee: refund requests, discount codes, per-country tax rates, waiver revocation.

Revision ID: 0084_listing_fee_controls
Revises: 0083_listing_fee_period
"""

from alembic import op
import sqlalchemy as sa

revision = "0084_listing_fee_controls"
down_revision = "0083_listing_fee_period"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listing_fee_policies", sa.Column("country_tax_rates", sa.JSON(), nullable=True))
    op.add_column("listing_fee_waivers", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "listing_fee_promotions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("jurisdiction_code", sa.String(10), nullable=False),
        sa.Column("percent_off", sa.Integer(), nullable=True),
        sa.Column("amount_off_minor", sa.BigInteger(), nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("max_redemptions", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_listing_fee_promotions_code", "listing_fee_promotions", ["code"], unique=True)
    # No constraint of its own: SQLite (local scripts) can't add one in place.
    op.add_column("listing_fee_quotes", sa.Column("promotion_id", sa.Integer(), nullable=True))
    op.create_table(
        "listing_fee_refund_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("payment_id", sa.Integer(), sa.ForeignKey("listing_fee_payments.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("decision_note", sa.String(500), nullable=False),
        sa.Column("decided_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_listing_fee_refund_requests_payment_id", "listing_fee_refund_requests", ["payment_id"])


def downgrade() -> None:
    op.drop_table("listing_fee_refund_requests")
    op.drop_column("listing_fee_quotes", "promotion_id")
    op.drop_table("listing_fee_promotions")
    op.drop_column("listing_fee_waivers", "revoked_at")
    op.drop_column("listing_fee_policies", "country_tax_rates")
