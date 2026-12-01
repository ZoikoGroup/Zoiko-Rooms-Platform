"""Encrypted owner details looked up for external listings

Additive table. Holds what a source's property-records API returned for a listing's address (owner names,
type, mailing address, owner-occupied), encrypted, plus a remembered "no owner on record" answer so the same
address is not requested again before it expires.

Revision ID: 0069_external_owner_records
Revises: 0068_external_listing_cache
Create Date: 2026-11-29 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0069_external_owner_records"
down_revision: Union[str, None] = "0068_external_listing_cache"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_owner_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.String(100), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("address_hash", sa.String(64), nullable=False),
        sa.Column("owner_found", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("payload_encrypted", sa.Text(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_id", "external_id", name="uq_eor_source_listing"),
    )
    op.create_index("ix_external_owner_records_source_id", "external_owner_records", ["source_id"])
    op.create_index("ix_external_owner_records_address_hash", "external_owner_records", ["address_hash"])
    op.create_index("ix_external_owner_records_expires_at", "external_owner_records", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_external_owner_records_expires_at", table_name="external_owner_records")
    op.drop_index("ix_external_owner_records_address_hash", table_name="external_owner_records")
    op.drop_index("ix_external_owner_records_source_id", table_name="external_owner_records")
    op.drop_table("external_owner_records")
