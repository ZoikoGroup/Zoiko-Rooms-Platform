"""Join the mobile app phase 2 migrations with main's

Both lines started from 0063_identity_face_match: main went on to 0081_us_outreach_policy, the mobile app branch
added 0064_mobile_phase_2 and 0065_message_blocks (saved rooms, push devices, quiet hours, account deletion, message
blocks). Their tables and columns don't overlap, so this merge revision only makes ``alembic upgrade head`` see one
head again. No schema change.

Revision ID: 0082_merge_mobile_phase_2
Revises: 0081_us_outreach_policy, 0065_message_blocks
Create Date: 2026-12-06 11:00:00.000000

"""
from typing import Sequence, Union


revision: str = "0082_merge_mobile_phase_2"
down_revision: Union[str, Sequence[str], None] = ("0081_us_outreach_policy", "0065_message_blocks")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
