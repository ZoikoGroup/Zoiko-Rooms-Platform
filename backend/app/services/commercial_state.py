"""The commercial state of an external partner arrangement (ZR-EXT-OC-002 SS8.1).

COMMERCIAL_DISABLED -> MODEL_APPROVED -> MARKET_CLEARED -> EXECUTED -> EFFECTIVE (-> EXPIRED / REVOKED)

The state is derived from what is stored, never set by hand, and each step needs all the ones before it:

* MODEL_APPROVED needs the environment switch ``EXTERNAL_PARTNER_FEE_SHARING_ENABLED`` AND an ACTIVE, in-window
  commercial policy for the market (a Founder/Board approval recorded as ``legal_approval_ref``).
* MARKET_CLEARED needs the market's Legal Pack to allow referral fees, with Legal and Commercial approval.
* EXECUTED needs an agreement signed by a verified signer: the e-sign event verified the signature AND the signer is the
  verified provider the agreement names (a signature by someone else is not an effective agreement, Q21).
* EFFECTIVE needs the agreement inside its term.

No path goes from INVITED, INTERESTED or EXECUTED straight to EFFECTIVE, and nothing here collects, splits or posts
money. The listing-fee-only agreement stays valid for introductions while fee sharing is DISABLED (Q22: a signed
agreement does not make an introduction fee-shared).
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_release import ProviderAgreement
from app.models.external_search import ExternalCommercialPolicy
from app.services.market_legal_pack import active_pack

DISABLED, MODEL_APPROVED, MARKET_CLEARED, EXECUTED, EFFECTIVE, EXPIRED, REVOKED = (
    "COMMERCIAL_DISABLED", "MODEL_APPROVED", "MARKET_CLEARED", "EXECUTED", "EFFECTIVE", "EXPIRED", "REVOKED",
)
ORDER = (DISABLED, MODEL_APPROVED, MARKET_CLEARED, EXECUTED, EFFECTIVE)


def _aware(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


def _policy(db: Session, market: str) -> ExternalCommercialPolicy | None:
    today = date.today()
    return db.scalar(
        select(ExternalCommercialPolicy).where(
            ExternalCommercialPolicy.market_code == market, ExternalCommercialPolicy.status == "ACTIVE",
            ExternalCommercialPolicy.effective_from <= today,
            (ExternalCommercialPolicy.effective_to.is_(None)) | (ExternalCommercialPolicy.effective_to >= today),
        ).limit(1)
    )


def signer_is_authorized(agreement: ProviderAgreement, verified_provider_ref: str | None) -> bool:
    """A verified signature by the provider the agreement names, who is the provider Zoiko verified for this unit."""
    return bool(
        agreement.signature_verified and verified_provider_ref and agreement.provider_ref == verified_provider_ref
        and (agreement.signed_name or agreement.envelope_ref)
    )


def commercial_state(
    db: Session, *, market: str, agreement: ProviderAgreement | None, verified_provider_ref: str | None,
    now: datetime | None = None,
) -> str:
    now = now or datetime.now(timezone.utc)
    if agreement is not None and agreement.status in ("TERMINATED", "SUPERSEDED"):
        return REVOKED
    if not settings.external_partner_fee_sharing_enabled or _policy(db, market) is None:
        return DISABLED
    pack = active_pack(db, market)
    if pack is None or not (pack.referral_fees_enabled and pack.commercial_approved and pack.legal_approved):
        return MODEL_APPROVED
    if agreement is None or agreement.status != "EXECUTED" or not signer_is_authorized(agreement, verified_provider_ref):
        return MARKET_CLEARED
    until = _aware(agreement.effective_until)
    if until is not None and until <= now:
        return EXPIRED
    started = _aware(agreement.executed_at)
    if started is not None and started > now:
        return EXECUTED  # signed, but its term has not begun
    return EFFECTIVE


def may_introduce_as_fee_shared(state: str) -> bool:
    """Only EFFECTIVE allows an introduction to be treated as a fee-shared lead (Q22, Q23)."""
    return state == EFFECTIVE
