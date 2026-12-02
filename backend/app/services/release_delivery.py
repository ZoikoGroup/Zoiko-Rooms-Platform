"""Deliver a release token to the provider (ZR-SEARCH-003 SS8 "secure case").

The token goes ONLY to the provider's own contact on file, never back to the
renter, and the email contains no renter data: the provider opens the link,
which redeems the token once and shows just the fields the renter allowed.
"""

from __future__ import annotations

from app.core.config import settings
from app.core.mailer import send_email
from app.models.external_release import ProviderAgreement
from app.models.external_search import ExternalOpportunity
from app.services.external_search_crypto import decrypt_contact

# ZR-EXT-004 (Appendix D).
NO_APPROVED_CHANNEL = (
    "We can't contact this provider through an approved channel. No renter details have been shared."
)


class DeliveryFailed(Exception):
    pass


def redeem_link(token: str, provider_ref: str) -> str:
    return f"{settings.email_site_url}/provider/introduction?token={token}&ref={provider_ref}"


def deliver_release_token(opp: ExternalOpportunity, agreement: ProviderAgreement, token: str) -> None:
    contact = decrypt_contact(opp.provider_contact_encrypted).strip()
    if "@" not in contact:
        raise DeliveryFailed("provider has no email address on file")
    ok = send_email(
        contact,
        "A Zoiko Rooms renter has chosen to share their details with you",
        heading="A renter chose to introduce themselves",
        body_lines=[
            "A renter you were invited to meet through Zoiko Rooms has chosen what to share with you.",
            "Use the secure button below to view it. The link works once and expires in 24 hours.",
            "Zoiko Rooms does not handle rent or deposits. Any tenancy payment is between you and the renter.",
        ],
        cta_label="View the introduction",
        cta_url=redeem_link(token, agreement.provider_ref),
    )
    if not ok:
        raise DeliveryFailed("email delivery failed")
