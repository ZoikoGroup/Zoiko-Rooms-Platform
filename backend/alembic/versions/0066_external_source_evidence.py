"""External source licence evidence, canonical candidate fields, source event receipts

Additive only: nullable columns (plus kill_switch with a false default) and one
new table. No existing row is changed.

Revision ID: 0066_external_source_evidence
Revises: 0065_provider_agreement_document
Create Date: 2026-11-26 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0066_external_source_evidence"
down_revision: Union[str, None] = "0065_provider_agreement_document"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_REGISTRY = (
    ("licence_id", sa.String(120)),
    ("licence_effective_from", sa.DateTime(timezone=True)),
    ("licence_expires_at", sa.DateTime(timezone=True)),
    ("contract_ref", sa.String(200)),
    ("allow_query", sa.Boolean()),
    ("allow_cache", sa.Boolean()),
    ("allow_resyndication", sa.Boolean()),
    ("allow_ai_processing", sa.Boolean()),
    ("includes_room_unit_records", sa.Boolean()),
    ("retention_days", sa.Integer()),
    ("max_acceptable_age_seconds", sa.Integer()),
    ("geography_limit", sa.JSON()),
    ("backlink_requirement", sa.String(200)),
    ("adapter_kind", sa.String(20)),
    ("webhook_secret_env", sa.String(100)),
    ("legal_approved_at", sa.DateTime(timezone=True)),
    ("security_approved_at", sa.DateTime(timezone=True)),
    ("live_verified_at", sa.DateTime(timezone=True)),
)
_OPPORTUNITY = (
    ("source_listing_id", sa.String(120)),
    ("inventory_scope", sa.String(20)),
    ("listing_status", sa.String(12)),
    ("room_availability", sa.String(24)),
    ("source_last_seen_at", sa.DateTime(timezone=True)),
    ("canonical_key", sa.String(64)),
    ("provenance", sa.JSON()),
)


def upgrade() -> None:
    for name, type_ in _REGISTRY:
        op.add_column("source_right_registry", sa.Column(name, type_, nullable=True))
    op.add_column(
        "source_right_registry",
        sa.Column("kill_switch", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    for name, type_ in _OPPORTUNITY:
        op.add_column("external_opportunities", sa.Column(name, type_, nullable=True))
    op.create_index("ix_external_opportunities_canonical_key", "external_opportunities", ["canonical_key"])
    op.create_table(
        "source_event_receipts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.String(100), nullable=False),
        sa.Column("event_id", sa.String(120), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_id", "event_id", name="uq_source_event_receipt"),
    )


def downgrade() -> None:
    op.drop_table("source_event_receipts")
    op.drop_index("ix_external_opportunities_canonical_key", table_name="external_opportunities")
    for name, _ in reversed(_OPPORTUNITY):
        op.drop_column("external_opportunities", name)
    op.drop_column("source_right_registry", "kill_switch")
    for name, _ in reversed(_REGISTRY):
        op.drop_column("source_right_registry", name)
