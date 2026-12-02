"""Provider agreement: document snapshot, signature evidence, and per-market Schedule A

Additive and nullable only -- no existing row or column is changed.

Revision ID: 0065_provider_agreement_document
Revises: 0064_external_release_gates
Create Date: 2026-11-25 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0065_provider_agreement_document"
down_revision: Union[str, None] = "0064_external_release_gates"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("external_market_legal_pack", sa.Column("agreement_schedule", sa.JSON(), nullable=True))
    op.add_column("provider_agreements", sa.Column("document_text", sa.Text(), nullable=True))
    op.add_column("provider_agreements", sa.Column("document_hash", sa.String(64), nullable=True))
    op.add_column("provider_agreements", sa.Column("signed_name", sa.String(200), nullable=True))
    op.add_column("provider_agreements", sa.Column("signature_evidence", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("provider_agreements", "signature_evidence")
    op.drop_column("provider_agreements", "signed_name")
    op.drop_column("provider_agreements", "document_hash")
    op.drop_column("provider_agreements", "document_text")
    op.drop_column("external_market_legal_pack", "agreement_schedule")
