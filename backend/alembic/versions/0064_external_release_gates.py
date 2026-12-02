"""ZR-SEARCH-003: zero-match proofs, conversion cases, provider agreements, renter permissions, introduction releases

Additive only -- five new tables; no existing table is altered.

Revision ID: 0064_external_release_gates
Revises: 0063_identity_face_match
Create Date: 2026-11-25 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0064_external_release_gates"
down_revision: Union[str, None] = "0063_identity_face_match"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "internal_search_proofs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("search_id", sa.String(40), nullable=False, unique=True),
        sa.Column("channel", sa.String(20), nullable=False, server_default="website"),
        sa.Column("filter_hash", sa.String(64), nullable=False),
        sa.Column("snapshot_version", sa.String(40), nullable=False),
        sa.Column("eligible_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checked_at", _TS, nullable=False),
        sa.Column("signature", sa.String(64), nullable=False),
        sa.Column("created_at", _TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "external_conversion_cases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("opportunity_id", sa.Integer(), sa.ForeignKey("external_opportunities.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("market_code", sa.String(2), nullable=True),
        sa.Column("state", sa.String(40), nullable=False, server_default="DISCOVERED"),
        sa.Column("state_history", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_at", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", _TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_external_conversion_cases_state", "external_conversion_cases", ["state"])
    op.create_table(
        "provider_agreements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("external_conversion_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider_ref", sa.String(120), nullable=False),
        sa.Column("market_code", sa.String(2), nullable=False),
        sa.Column("terms_version", sa.String(40), nullable=False),
        sa.Column("signature_provider", sa.String(40), nullable=True),
        sa.Column("envelope_ref", sa.String(120), nullable=True, unique=True),
        sa.Column("signature_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(20), nullable=False, server_default="DRAFT"),
        sa.Column("fee_schedule_ref", sa.String(120), nullable=True),
        sa.Column("executed_at", _TS, nullable=True),
        sa.Column("effective_until", _TS, nullable=True),
        sa.Column("created_at", _TS, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('DRAFT','EXECUTED','SUPERSEDED','EXPIRED','TERMINATED')", name="ck_pa_status"),
    )
    op.create_index("ix_provider_agreements_case_id", "provider_agreements", ["case_id"])
    op.create_table(
        "renter_disclosure_permissions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("external_conversion_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("renter_user_id", sa.Integer(), sa.ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider_ref", sa.String(120), nullable=False),
        sa.Column("purpose", sa.String(80), nullable=False),
        sa.Column("field_set", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("legal_basis", sa.String(60), nullable=False, server_default="CONSENT"),
        sa.Column("granted_at", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", _TS, nullable=True),
        sa.Column("revoked_at", _TS, nullable=True),
    )
    op.create_index("ix_renter_disclosure_permissions_case_id", "renter_disclosure_permissions", ["case_id"])
    op.create_index("ix_renter_disclosure_permissions_renter_user_id", "renter_disclosure_permissions", ["renter_user_id"])
    op.create_table(
        "introduction_releases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("external_conversion_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("permission_id", sa.Integer(), sa.ForeignKey("renter_disclosure_permissions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("agreement_id", sa.Integer(), sa.ForeignKey("provider_agreements.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recipient", sa.String(120), nullable=False),
        sa.Column("allowed_fields", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("policy_snapshot", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", _TS, nullable=False),
        sa.Column("used_at", _TS, nullable=True),
        sa.Column("released_at", _TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_introduction_releases_case_id", "introduction_releases", ["case_id"])


def downgrade() -> None:
    op.drop_table("introduction_releases")
    op.drop_table("renter_disclosure_permissions")
    op.drop_table("provider_agreements")
    op.drop_table("external_conversion_cases")
    op.drop_table("internal_search_proofs")
