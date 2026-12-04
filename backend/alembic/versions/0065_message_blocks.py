"""Blocking in renter-host messaging (store user-generated content rules)

Revision ID: 0065_message_blocks
Revises: 0064_mobile_phase_2
Create Date: 2026-12-01 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0065_message_blocks"
down_revision: Union[str, None] = "0064_mobile_phase_2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "message_blocks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("blocker_key", sa.String(40), nullable=False),
        sa.Column("blocked_key", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("blocker_key", "blocked_key", name="uq_message_blocks_pair"),
    )
    op.create_index("ix_message_blocks_blocker_key", "message_blocks", ["blocker_key"])
    op.create_index("ix_message_blocks_blocked_key", "message_blocks", ["blocked_key"])


def downgrade() -> None:
    op.drop_index("ix_message_blocks_blocked_key", table_name="message_blocks")
    op.drop_index("ix_message_blocks_blocker_key", table_name="message_blocks")
    op.drop_table("message_blocks")
