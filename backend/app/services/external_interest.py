"""A visitor's interest in an external room, kept safely until they have an account.

The gap this closes: a visitor clicks "interested" on a room from another source without being signed in. We
must be able to tell, after they sign up, that THIS person asked about THAT room, without ever contacting the
provider on the visitor's behalf before they have consented.

* ``capture``: the visitor leaves an email and phone, after seeing a plain notice. We keep them (encrypted) with
  the room (a handle re-sealed for ``external_interest_ttl_days``) and hand back a private secret that only that
  browser holds. Nothing is sent to anyone.
* ``claim_for_user``: once the person is signed in, interests for their email are linked to their account and
  turned into opportunities, ready for the normal consent step. A link needs proof: either the browser presents
  the secret (the same visitor who left the details), or the account's email is confirmed. So nobody can pick up
  an interest by typing someone else's email.
* Everything personal (email, phone, the room) is wiped at the moment of linking, or at expiry.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.field_encryption import encrypt_text
from app.models.external_search import ExternalOpportunity, ExternalPendingInterest
from app.models.user_account import UserAccount
from app.services.provider_journey import contact_hash
from app.services.website_card_claim import claim_sealed
from app.services.website_card_handle import HandleInvalid, card_ref, open_handle, seal

logger = logging.getLogger(__name__)

NOTICE_VERSION = "ZR-INTEREST-NOTICE-1"
NOTICE_TEXT = (
    "Zoiko Rooms keeps your email and phone for up to {days} days only to continue your request once you create an "
    "account. Nothing is shared with the provider until you have signed in and chosen what to share."
)
_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class InterestRejected(ValueError):
    """The details or the room were not acceptable (the message is safe to show the visitor)."""


@dataclass(frozen=True)
class Captured:
    secret: str
    expires_at: datetime


@dataclass
class ClaimResult:
    claimed: list[dict[str, Any]] = field(default_factory=list)
    awaiting_email_confirmation: int = 0


def normalise_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if not 7 <= len(digits) <= 15:
        raise InterestRejected("Please enter a valid phone number.")
    return ("+" if (raw or "").strip().startswith("+") else "") + digits


def _secret_hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def ttl() -> timedelta:
    return timedelta(days=max(settings.external_interest_ttl_days, 1))


def capture(
    db: Session, *, handle: str, email: str, phone: str, now: datetime | None = None
) -> Captured:
    """Save the visitor's interest in the room behind ``handle``. Raises InterestRejected or HandleInvalid."""
    now = now or datetime.now(timezone.utc)
    email = (email or "").strip()
    if not _EMAIL.match(email) or len(email) > 254:
        raise InterestRejected("Please enter a valid email address.")
    phone = normalise_phone(phone)
    card, cand, opp_id = open_handle(handle)  # HandleInvalid: expired or not ours
    private = cand if cand is not None else (db.get(ExternalOpportunity, opp_id) if opp_id else None)

    db.execute(delete(ExternalPendingInterest).where(ExternalPendingInterest.expires_at <= now))
    e_hash, ref = contact_hash(email) or "", card_ref(private, card)
    secret = secrets.token_urlsafe(24)
    expires = now + ttl()
    row = db.scalar(
        select(ExternalPendingInterest).where(
            ExternalPendingInterest.email_hash == e_hash, ExternalPendingInterest.card_ref == ref,
            ExternalPendingInterest.claimed_at.is_(None),
        )
    )
    if row is None:
        row = ExternalPendingInterest(email_hash=e_hash, card_ref=ref, created_at=now, expires_at=expires)
        db.add(row)
    row.secret_hash = _secret_hash(secret)
    row.email_encrypted = encrypt_text(email)
    row.phone_encrypted = encrypt_text(phone)
    row.payload_encrypted = seal(card, private, ttl_seconds=int(ttl().total_seconds()))
    row.area = ", ".join(p for p in (card.location_city, card.location_region) if p)[:200]
    row.notice_version = NOTICE_VERSION
    row.expires_at = expires
    db.flush()
    return Captured(secret, expires)


def _card_view(card: Any) -> dict[str, Any]:
    """Only what the page needs to show which room: never the owner, contact, address or source."""
    return {
        "location_city": card.location_city, "location_region": card.location_region,
        "location_country": card.location_country, "room_type": card.room_type,
        "rent_monthly": card.rent_monthly, "currency": card.currency,
    }


def claim_for_user(
    db: Session, user: UserAccount, secrets_held: list[str], *, trace_id: str = "", now: datetime | None = None
) -> ClaimResult:
    """Link this signed-in user's saved interests (newest first) and wipe the personal details kept for them."""
    now = now or datetime.now(timezone.utc)
    held = {_secret_hash(s) for s in secrets_held if isinstance(s, str) and s}
    result = ClaimResult()
    e_hash = contact_hash(user.email)
    if not e_hash:
        return result
    rows = db.scalars(
        select(ExternalPendingInterest)
        .where(
            ExternalPendingInterest.email_hash == e_hash, ExternalPendingInterest.claimed_at.is_(None),
            ExternalPendingInterest.expires_at > now,
        )
        .order_by(ExternalPendingInterest.created_at.desc(), ExternalPendingInterest.id.desc())
    ).all()
    for row in rows:
        if not (user.email_verified or (row.secret_hash and row.secret_hash in held)):
            result.awaiting_email_confirmation += 1  # a confirmed email, or the visitor's own browser, is needed
            continue
        try:
            card, cand, opp_id = open_handle(row.payload_encrypted or "")  # already an encrypted, sealed handle
            opp = claim_sealed(db, user, trace_id=trace_id, card=card, cand=cand, shared_opp_id=opp_id,
                               channel="website_interest")
        except Exception as exc:  # noqa: BLE001 - a room that has gone away must not block the others
            logger.warning("saved interest %s could not be linked: %s", row.id, type(exc).__name__, exc_info=True)
            row.expires_at = now
            _wipe(row)
            continue
        row.claimed_by_user_id, row.claimed_at = user.id, now
        _wipe(row)
        result.claimed.append({"opportunity_id": opp.id, "card": _card_view(card)})
    db.flush()
    return result


def _wipe(row: ExternalPendingInterest) -> None:
    row.email_encrypted = row.phone_encrypted = row.payload_encrypted = row.secret_hash = None


def wipe_pending(row: ExternalPendingInterest, now: datetime | None = None) -> None:
    """End a saved interest and erase everything personal in it (used when the request can go no further)."""
    row.expires_at = now or datetime.now(timezone.utc)
    _wipe(row)


def purge_expired(db: Session, now: datetime | None = None) -> int:
    return db.execute(
        delete(ExternalPendingInterest).where(ExternalPendingInterest.expires_at <= (now or datetime.now(timezone.utc)))
    ).rowcount or 0


__all__ = [
    "Captured", "ClaimResult", "HandleInvalid", "InterestRejected", "NOTICE_TEXT", "NOTICE_VERSION",
    "capture", "claim_for_user", "purge_expired",
]
