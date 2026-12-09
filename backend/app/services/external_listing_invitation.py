"""Admin-sent "list your room on Zoiko Rooms" invitation for one cached external room.

Unlike the renter-triggered outreach (``provider_journey``), no renter asked for this: an admin looks at a
stored external room and chooses to invite the provider to claim and list it. So the message makes no
claim about renter demand. It follows the same rules as every provider message (outreach_templates):

* it says who we are (Zoiko Rooms, a trading name of the market's legal entity) and why we are writing;
* it never says the room or provider is verified, approved or partnered, and promises no renters;
* it states the only cost (the Listing Fee), that Zoiko Rooms takes no rental commission and does not
  collect rent;
* it offers a plain decline and an opt-out that is honoured through the suppression list, and a privacy link.

Sending fails closed. All of these must hold, and the reasons are shown to the admin when one does not:
provider outreach is switched on, the source's registry row allows direct contact by EMAIL, the market's
approved Legal Pack allows email outreach, the room has a stored email, the contact has not opted out, and
that room was not already invited recently. The address and owner are never put in the email.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.field_encryption import decrypt_text
from app.models.external_search import ExternalListingCache, ExternalListingInvitation, ProviderSuppression
from app.services.audit_ext import log_external_search_event
from app.services.external_outreach import OUTREACH_FLAG
from app.services.feature_flags import is_enabled
from app.services.market_legal_pack import active_pack, outreach_channel_allowed
from app.services.provider_journey import contact_hash
from app.services.source_licence import CONTACT_OUTREACH, evaluate_use
from app.services.source_rights_registry import registry

TEMPLATE_VERSION = "ZR-LISTING-INVITE-1.0"
SUBJECT = "Zoiko Rooms: you're invited to list your room"
TOKEN_TTL_DAYS = 60
REINVITE_AFTER_DAYS = 30
DEFAULT_ENTITY = "Zoiko Realty Group Inc."
DEFAULT_PRIVACY_URL = "https://www.zoikorooms.com/privacy"

# Never appear in an invitation (mirrors outreach_templates.FORBIDDEN_PHRASES, plus promises about renters).
FORBIDDEN_PHRASES = (
    "your listing is verified", "zoiko rooms verified", "approved by zoiko rooms", "partnered",
    "book now on zoiko rooms", "verified, qualified renters", "is your room still available",
    "guaranteed", "we have renters", "tenants waiting",
)


# Plain words for the reasons a source's rights can refuse contact (shared by the email and the letter).
BLOCKER_TEXT = {
    "KILL_SWITCH": "The source's kill switch is on", "SOURCE_NOT_ACTIVE": "The source is not active",
    "OUTREACH_NOT_ALLOWED": "The source does not allow direct contact", "LICENCE_EXPIRED": "The source licence has expired",
    "QUERY_NOT_ALLOWED": "The source licence does not allow use",
}


class InviteBlocked(Exception):
    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


@dataclass(frozen=True)
class Eligibility:
    reasons: tuple[str, ...] = ()
    channel: str | None = None

    @property
    def ok(self) -> bool:
        return not self.reasons


@dataclass(frozen=True)
class Room:
    """One cached external room, decrypted. Server-side only: the admin page reads it, a renter never does."""

    source_id: str
    external_id: str
    data: dict[str, Any]
    fetched_at: datetime
    expires_at: datetime

    def get(self, key: str) -> Any:
        return self.data.get(key)

    @property
    def contact(self) -> str:
        return str(self.data.get("provider_contact") or "").strip()


# -- the stored rooms ---------------------------------------------------------------------------

def load_rooms(db: Session, *, now: datetime | None = None, limit: int = 100, source_id: str | None = None) -> list[Room]:
    now = now or datetime.now(timezone.utc)
    stmt = select(ExternalListingCache).where(
        ExternalListingCache.external_id != "", ExternalListingCache.expires_at > now,
        ExternalListingCache.payload_encrypted.isnot(None),
    )
    if source_id:
        stmt = stmt.where(ExternalListingCache.source_id == source_id)
    out: list[Room] = []
    for row in db.scalars(stmt.order_by(ExternalListingCache.fetched_at.desc(), ExternalListingCache.id).limit(limit)):
        try:
            data = json.loads(decrypt_text(row.payload_encrypted or ""))
        except Exception:  # noqa: BLE001 - one unreadable row must not hide the rest
            continue
        out.append(Room(row.source_id, row.external_id, data, row.fetched_at, row.expires_at))
    return out


def load_room(db: Session, source_id: str, external_id: str, *, now: datetime | None = None) -> Room | None:
    now = now or datetime.now(timezone.utc)
    row = db.scalar(
        select(ExternalListingCache).where(
            ExternalListingCache.source_id == source_id, ExternalListingCache.external_id == external_id[:200],
            ExternalListingCache.expires_at > now,
        )
    )
    if row is None or not row.payload_encrypted:
        return None
    return Room(row.source_id, row.external_id, json.loads(decrypt_text(row.payload_encrypted)), row.fetched_at, row.expires_at)


# -- who may be invited ---------------------------------------------------------------------------

def _recent_invitation(db: Session, source_id: str, external_id: str, now: datetime) -> ExternalListingInvitation | None:
    return db.scalar(
        select(ExternalListingInvitation)
        .where(
            ExternalListingInvitation.source_id == source_id, ExternalListingInvitation.external_id == external_id[:200],
            ExternalListingInvitation.status.in_(("SENT", "OPTED_OUT", "LETTER")),
            ExternalListingInvitation.sent_at > now - timedelta(days=REINVITE_AFTER_DAYS),
        )
        .order_by(ExternalListingInvitation.sent_at.desc())
        .limit(1)
    )


def last_invitation(db: Session, source_id: str, external_id: str) -> ExternalListingInvitation | None:
    return db.scalar(
        select(ExternalListingInvitation)
        .where(ExternalListingInvitation.source_id == source_id, ExternalListingInvitation.external_id == external_id[:200])
        .order_by(ExternalListingInvitation.sent_at.desc())
        .limit(1)
    )


def eligibility(db: Session, room: Room, *, now: datetime | None = None) -> Eligibility:
    now = now or datetime.now(timezone.utc)
    reasons: list[str] = []
    if not is_enabled(db, OUTREACH_FLAG):
        reasons.append("Provider outreach is switched off")
    rule = registry.get(room.source_id)
    market = room.get("country")
    if not rule:
        reasons.append("The source is not active in the Source Rights Registry")
    else:
        reasons += [BLOCKER_TEXT.get(b, f"Source rule: {b}") for b in evaluate_use(rule, purpose=CONTACT_OUTREACH, market=market)]
        if "EMAIL" not in (rule.get("outreach_channels") or []):
            reasons.append("Email is not a permitted channel for this source")
    if not outreach_channel_allowed(db, market, "EMAIL"):
        reasons.append(f"No approved Market Legal Pack allows email outreach in {market or 'this market'}")
    contact = room.contact
    h = contact_hash(contact)
    if "@" not in contact:
        reasons.append("No email address is stored for this room")
    elif db.scalar(
        select(ProviderSuppression.id)
        .where(or_(ProviderSuppression.contact_hash == h, ProviderSuppression.source_id == room.source_id))
        .limit(1)
    ) is not None:
        reasons.append("This provider has opted out of contact")
    recent = _recent_invitation(db, room.source_id, room.external_id, now)
    if recent is not None:
        reasons.append(f"Already invited on {recent.sent_at.date().isoformat()}")
    # ZR-EXT-OC-002 SS5.1: the contact decision (switches, subscriber class, lawful basis, template, cap, suppression).
    from app.services import contact_policy

    decided = contact_policy.decide_contact_for_room(
        db, source_id=room.source_id, external_id=room.external_id, market=market, contact=contact,
        contact_kind=room.get("provider_contact_kind"), template_version=TEMPLATE_VERSION, record=False, now=now,
    )
    reasons += [f"Contact policy: {r}" for r in decided.reasons]
    return Eligibility(tuple(dict.fromkeys(reasons)), "EMAIL" if not reasons else None)


# -- the message ---------------------------------------------------------------------------------

def _source_category(rule: dict[str, Any] | None) -> str:
    return {
        "PARTNER_FEED": "a listings feed from a partner agency",
        "LICENSED_API": "a licensed property listings service",
        "PUBLIC_FETCH": "your publicly advertised listing",
    }.get(str((rule or {}).get("acquisition_mode")), "a publicly advertised room listing")


def _end_sentence(name: str) -> str:
    """``name`` followed by one full stop. A company name such as "Zoiko Realty Group Inc." already ends in one, and
    must not be given a second ("Inc..")."""
    return name if name.rstrip().endswith(".") else f"{name}."


def _label(raw: Any) -> str:
    text = " ".join(str(raw or "").replace("_", " ").split()).lower()
    return text.capitalize() if text else "Room"


def room_summary(room: Room) -> dict[str, str]:
    """The non-identifying words the invitation (and its page) may show: area, type, rent. Never the address."""
    area = ", ".join(p for p in (room.get("city"), room.get("region")) if p) or "your area"
    minor = room.get("advertised_price_minor")
    rent = ""
    if isinstance(minor, (int, float)):
        amount = minor / 100 * (52 / 12 if room.get("price_period") == "WEEK" else 1)
        rent = f"{room.get('currency') or ''} {amount:,.0f} / month".strip()
    facts = [_label(room.get("room_type"))]
    if isinstance(room.get("bedrooms"), int):
        facts.append("Studio" if room.get("bedrooms") == 0 else f"{room.get('bedrooms')} bed")
    if room.get("bathrooms") is not None:
        facts.append(f"{room.get('bathrooms'):g} bath")
    return {"area": area, "room_type": _label(room.get("room_type")), "rent_text": rent, "facts": " · ".join(facts)}


@dataclass(frozen=True)
class Invitation:
    subject: str
    heading: str
    body_lines: list[str] = field(default_factory=list)
    cta_label: str = "See your options"
    cta_url: str = ""

    @property
    def text(self) -> str:
        return "\n\n".join([self.heading, *self.body_lines, f"{self.cta_label}: {self.cta_url}"])


def build_invitation(
    db: Session, room: Room, *, cta_url: str, opt_out_url: str | None = None
) -> tuple[Invitation, dict[str, str]]:
    """The invitation for a room, and the entity/privacy words it uses (kept so the page can repeat them)."""
    pack = active_pack(db, room.get("country"))
    entity = (pack.sender_legal_entity if pack and pack.sender_legal_entity else DEFAULT_ENTITY)
    privacy = (pack.privacy_notice_url if pack and pack.privacy_notice_url else DEFAULT_PRIVACY_URL)
    s = room_summary(room)
    rent = f" at {s['rent_text']}" if s["rent_text"] else ""
    lines = [
        f"We are Zoiko Rooms, a trading name of {_end_sentence(entity)} We came across a room that appears to be advertised in "
        f"{s['area']} and are writing to invite you to list it with us. We found your contact details on "
        f"{_source_category(registry.get(room.source_id))}.",
        f"The room we saw: {s['facts']}{rent}.",
        "If you would like to, you can claim this room and list it yourself on Zoiko Rooms. Before anything is "
        "published you would complete our standard identity, property and authority checks. Providers pay only the "
        "applicable Listing Fee. Zoiko Rooms charges no rental commission and does not collect rent.",
        "You do not need to do anything. If this is not for you, simply ignore this message and nothing further "
        "happens, or ask us not to contact you again. Your contact details are not shared with anyone.",
        f"Do not want to hear from us? Opt out here: {opt_out_url or cta_url}",
        f"How we handle your information: {privacy}",
        f"Zoiko Rooms, {entity}",
    ]
    return Invitation(SUBJECT, "You're invited to list your room on Zoiko Rooms", lines, "See your options", cta_url), {
        "entity": entity, "privacy_url": privacy, **s,
    }


# -- signed link --------------------------------------------------------------------------------

def _key() -> bytes:
    return f"{settings.jwt_secret}:zr-listing-invite".encode()


def make_token(invitation_id: int, *, ttl_days: int = TOKEN_TTL_DAYS) -> str:
    payload = f"li:{invitation_id}:{int(time.time()) + ttl_days * 86400}"
    sig = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:40]
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=") + "." + sig


def read_token(token: str) -> int:
    """The invitation id from a link; PermissionError if forged, expired, or a different kind of link."""
    try:
        encoded, sig = token.split(".", 1)
        payload = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
        kind, invitation_id, expires = payload.split(":")
    except (ValueError, UnicodeDecodeError):
        raise PermissionError("This link is not valid.") from None
    expected = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:40]
    if kind != "li" or not hmac.compare_digest(sig, expected):
        raise PermissionError("This link is not valid.")
    if int(expires) < time.time():
        raise PermissionError("This link has expired.")
    return int(invitation_id)


def invite_url(token: str, *, opt_out: bool = False) -> str:
    return f"{settings.email_site_url}/provider/invite?token={token}" + ("&action=opt-out" if opt_out else "")


# -- sending -------------------------------------------------------------------------------------

def preview(db: Session, room: Room) -> dict[str, Any]:
    """What would be sent, with placeholder links, plus whether it can be sent and why not."""
    inv, _ = build_invitation(db, room, cta_url="[your personal link, created when sent]",
                              opt_out_url="[your personal opt-out link]")
    elig = eligibility(db, room)
    return {
        "subject": inv.subject, "heading": inv.heading, "body_lines": inv.body_lines, "cta_label": inv.cta_label,
        "template_version": TEMPLATE_VERSION, "can_send": elig.ok, "blocked_reasons": list(elig.reasons),
        "to": room.contact if "@" in room.contact else None,
    }


def send(db: Session, room: Room, *, admin_id: int, correlation_id: str = "", now: datetime | None = None) -> ExternalListingInvitation:
    """Send the invitation now. Raises InviteBlocked (with the reasons) when any gate fails; nothing is sent then."""
    from app.core.mailer import send_email

    now = now or datetime.now(timezone.utc)
    elig = eligibility(db, room, now=now)
    if not elig.ok:
        log_external_search_event(
            db, action="listing_invite.blocked", resource_type="external_listing", resource_id=f"{room.source_id}:{room.external_id}",
            correlation_id=correlation_id, reason=f"admin:{admin_id};" + "|".join(elig.reasons)[:400],
        )
        raise InviteBlocked(list(elig.reasons))

    from app.services import contact_policy

    contact_policy.decide_contact_for_room(  # the receipt for this send (SS5.1); it was allowed just above
        db, source_id=room.source_id, external_id=room.external_id, market=room.get("country"), contact=room.contact,
        contact_kind=room.get("provider_contact_kind"), template_version=TEMPLATE_VERSION, now=now,
    )
    s = room_summary(room)
    _, words = build_invitation(db, room, cta_url="")
    row = ExternalListingInvitation(
        source_id=room.source_id, external_id=room.external_id[:200], contact_hash=contact_hash(room.contact) or "",
        status="SENT", template_version=TEMPLATE_VERSION, area=s["area"][:200], room_type=s["room_type"][:80],
        rent_text=s["rent_text"][:80], sender_entity=words["entity"][:200], privacy_url=words["privacy_url"][:300],
        sent_by_admin_id=admin_id, sent_at=now,
    )
    db.add(row)
    db.flush()
    token = make_token(row.id)
    inv, _ = build_invitation(db, room, cta_url=invite_url(token), opt_out_url=invite_url(token, opt_out=True))
    delivered = send_email(room.contact, inv.subject, heading=inv.heading, body_lines=inv.body_lines,
                           cta_label=inv.cta_label, cta_url=inv.cta_url)
    row.status = "SENT" if delivered else "FAILED"
    log_external_search_event(
        db, action="listing_invite.sent" if delivered else "listing_invite.failed", resource_type="external_listing",
        resource_id=f"{room.source_id}:{room.external_id}", correlation_id=correlation_id,
        reason=f"admin:{admin_id};invitation:{row.id};template:{TEMPLATE_VERSION}", after_state=row.status,
    )
    db.commit()
    return row


# -- the provider's side (no account) -------------------------------------------------------------

def _row_for(db: Session, token: str) -> ExternalListingInvitation:
    row = db.get(ExternalListingInvitation, read_token(token))
    if row is None:
        raise PermissionError("This link is not valid.")
    return row


def public_view(db: Session, token: str) -> dict[str, Any]:
    row = _row_for(db, token)
    return {
        "status": "OPTED_OUT" if row.opted_out_at else "ACTIVE",
        "responded": row.responded_at is not None,
        "claimed": bool(row.listing_id),
        "area": row.area, "room_type": row.room_type, "rent_text": row.rent_text,
        "sender_entity": row.sender_entity or DEFAULT_ENTITY, "privacy_url": row.privacy_url or DEFAULT_PRIVACY_URL,
    }


def opt_out(db: Session, token: str, *, correlation_id: str = "") -> dict[str, Any]:
    """Honour "do not contact me again": add the contact to the suppression list. Safe to repeat."""
    row = _row_for(db, token)
    if row.contact_hash and not db.scalar(select(ProviderSuppression.id).where(ProviderSuppression.contact_hash == row.contact_hash)):
        db.add(ProviderSuppression(contact_hash=row.contact_hash, source_id=None, reason="OPT_OUT",
                                   note="listing invitation opt-out", created_by="provider"))
    if row.opted_out_at is None:
        row.opted_out_at = datetime.now(timezone.utc)
        row.status = "OPTED_OUT"
        log_external_search_event(
            db, action="listing_invite.opted_out", resource_type="external_listing_invitation", resource_id=str(row.id),
            correlation_id=correlation_id, reason="provider",
        )
    db.commit()
    return public_view(db, token)
