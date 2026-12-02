"""Record the US provider-outreach policy on the active US legal pack

Data only, no schema change. It fills in the policy ONLY where nobody has recorded one yet: the active US pack must exist
and have an empty lawful-basis note. A pack where Legal (or an admin) has already written a note, URL or address is never
overwritten, and no market is activated by this. The lawful-basis wording is a first draft written from how the invitation
works; Legal should review it, and can replace it any time with
``python setup_external_sources.py set-outreach-policy US --lawful-basis ... --privacy-url ... --postal-address ...``.

Revision ID: 0081_us_outreach_policy
Revises: 0080_user_has_password
Create Date: 2026-12-02 18:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0081_us_outreach_policy"
down_revision: Union[str, None] = "0080_user_has_password"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LAWFUL_BASIS = (
    "DRAFT, pending Legal review: we contact property providers and listing agents named on public rental listings, "
    "to invite them to list their available rooms on Zoiko Rooms. Each email identifies Zoiko Rooms and carries a "
    "one-click opt-out, which we honour and keep on a suppression list."
)
PRIVACY_URL = "https://zoikorooms.com/legal/privacy-notice"
POSTAL_ADDRESS = "Zoiko Rooms, 1401 21st Street, Suite R, Sacramento, CA 95811, USA"


def upgrade() -> None:
    bind = op.get_bind()
    pack = sa.table(
        "external_market_legal_pack",
        sa.column("id", sa.Integer), sa.column("market_code", sa.String), sa.column("status", sa.String),
        sa.column("version", sa.Integer), sa.column("lawful_basis_note", sa.Text),
        sa.column("privacy_notice_url", sa.String), sa.column("sender_postal_address", sa.Text),
        sa.column("allow_individual_outreach", sa.Boolean),
    )
    row = bind.execute(
        sa.select(pack.c.id, pack.c.lawful_basis_note)
        .where(pack.c.market_code == "US", pack.c.status == "ACTIVE")
        .order_by(pack.c.version.desc()).limit(1)
    ).first()
    if row is None or (row.lawful_basis_note or "").strip():
        return  # no active US pack, or a policy was already recorded: leave it exactly as it is
    bind.execute(
        pack.update().where(pack.c.id == row.id).values(
            lawful_basis_note=LAWFUL_BASIS, privacy_notice_url=PRIVACY_URL,
            sender_postal_address=POSTAL_ADDRESS, allow_individual_outreach=True,
        )
    )


def downgrade() -> None:
    pass  # a recorded policy is never removed automatically
