"""Shared cache of rooms fetched from source APIs

Additive table. Lets a search reuse rooms another search already fetched, so a source's request allowance
is not spent twice for the same city.

Revision ID: 0068_external_listing_cache
Revises: 0067_external_discovery_jobs
Create Date: 2026-11-27 18:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0068_external_listing_cache"
down_revision: Union[str, None] = "0067_external_discovery_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_listing_cache",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.String(100), nullable=False),
        sa.Column("city_key", sa.String(120), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False, server_default=""),
        sa.Column("payload_encrypted", sa.Text(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_id", "city_key", "external_id", name="uq_elc_source_city_listing"),
    )
    op.create_index("ix_external_listing_cache_source_id", "external_listing_cache", ["source_id"])
    op.create_index("ix_external_listing_cache_expires_at", "external_listing_cache", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_external_listing_cache_expires_at", table_name="external_listing_cache")
    op.drop_index("ix_external_listing_cache_source_id", table_name="external_listing_cache")
    op.drop_table("external_listing_cache")
