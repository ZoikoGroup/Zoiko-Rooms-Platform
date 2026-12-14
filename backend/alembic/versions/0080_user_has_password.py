"""Accounts made through Google sign-in have no password until one is set

Additive: one boolean column, true for every existing account.

Revision ID: 0080_user_has_password
Revises: 0079_user_social_identities
Create Date: 2026-12-02 16:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0080_user_has_password"
down_revision: Union[str, None] = "0079_user_social_identities"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("user_accounts", sa.Column("has_password", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("user_accounts", "has_password")
