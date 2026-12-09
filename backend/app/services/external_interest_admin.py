"""The admin's view of customers who showed interest in an external room.

One entry per interested customer and room, at whichever stage they are at:

* ``WAITING_SIGNUP``: they clicked interested and left an email and phone, but have not created an account yet;
* ``SIGNED_UP``: their account is linked to the room (an opportunity they own) and they have not yet asked us to
  contact the provider;
* ``REQUESTED``: they chose what to share and asked us to contact the provider.

For each, the admin sees the customer, the room (including the exact address, the provider's contact and the
owner, none of which a renter ever sees) and can send the owner an invitation:

* by email, only to a contact the source gave (a listing agent or office), never to a typed address;
* otherwise by post: a printable letter to the owner's mailing address. RentCast's owner record has a name and a
  mailing address but no email or phone, so a letter is how the owner is reached.

The owner is looked up (one request to the source) the first time an admin opens the entry, and kept encrypted.
Nothing here is reachable by a renter. The room is identified by its stable ``dedupe_hash`` so the same room is
looked up once and invited once, however many customers asked about it and whatever stage they are at.
"""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import quote
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.field_encryption import decrypt_text, encrypt_text
from app.models.external_search import (
    ExternalInterestOutcome, ExternalListingInvitation, ExternalOpportunity, ExternalPendingInterest, ProviderSuppression,
)
from app.models.user_account import UserAccount
from app.services import external_listing_invitation as invites
from app.services import external_owner_lookup as owners
from app.services import source_budget
from app.services.audit_ext import log_external_search_event
from app.services.external_outreach import OUTREACH_FLAG
from app.services.external_search_crypto import decrypt_contact, encrypt_optional
from app.services.external_interest import wipe_pending
from app.services.feature_flags import is_enabled
from app.services.market_legal_pack import outreach_channel_allowed
from app.services.provider_journey import contact_hash
from app.services.source_licence import CONTACT_OUTREACH, evaluate_use
from app.services.source_rights_registry import registry
from app.services.website_card_handle import HandleInvalid, open_handle

LETTER_VERSION = "ZR-OWNER-LETTER-1.0"
LETTER_STATUS = "LETTER"
POST_CHANNEL = "POST"

WAITING_SIGNUP, SIGNED_UP, REQUESTED = "WAITING_SIGNUP", "SIGNED_UP", "REQUESTED"


@dataclass
class Interest:
    key: str  # "opp-12" or "pending-5": what the admin screen passes back
    stage: str
    created_at: datetime
    customer: dict[str, Any]
    consent: dict[str, Any]
    room: invites.Room  # keyed by the room's stable hash, not by the customer
    opp: ExternalOpportunity | None = None
    pending: ExternalPendingInterest | None = None
    outreach_status: str | None = None


# -- correcting the provider's email ----------------------------------------------------------

_EMAIL_SHAPE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]{2,}$")


def set_provider_email(db: Session, interest: Interest, email: str) -> str:
    """The super admin corrects the address the invitation goes to (a wrong, outdated or test address). Works for a
    customer who has signed up (the saved room) and for one who has only left details (the room kept inside their
    saved interest). Nothing is sent by this; the usual policy checks still run on send."""
    cleaned = (email or "").strip()
    if len(cleaned) > 254 or not _EMAIL_SHAPE.match(cleaned):
        raise ValueError("Enter one valid email address.")
    if interest.opp is not None:
        interest.opp.provider_contact_encrypted = encrypt_optional(cleaned)
        db.flush()
        return cleaned
    row = interest.pending
    if row is None or not row.payload_encrypted:
        raise ValueError("This entry has no saved room yet, so its contact cannot be edited.")
    try:
        payload = json.loads(decrypt_text(row.payload_encrypted))
        candidate = payload.get("cand")
    except (ValueError, TypeError, AttributeError):
        candidate = None
    if not isinstance(candidate, dict):
        raise ValueError("This entry has no saved room yet, so its contact cannot be edited.")
    candidate["provider_contact"] = cleaned
    # Same sealed payload, same expiry: only the contact changes, so the 7-day limit on the saved details still holds.
    row.payload_encrypted = encrypt_text(json.dumps(payload, separators=(",", ":")))
    db.flush()
    return cleaned


# -- building the entries ---------------------------------------------------------------------

def _room_key(dedupe_hash: str | None, fallback: str) -> str:
    return owners.room_key(dedupe_hash, fallback)  # the same key the website's owner check stores under


def _room_from_opportunity(opp: ExternalOpportunity) -> invites.Room:
    facts = opp.raw_data if isinstance(opp.raw_data, dict) else {}
    data = {
        "city": opp.approx_location, "region": None, "country": opp.market_code, "room_type": opp.room_type,
        "advertised_price_minor": opp.advertised_price_minor, "currency": opp.advertised_price_currency,
        "price_period": opp.price_period, "provider_name": opp.provider_name,
        "provider_contact": decrypt_contact(opp.provider_contact_encrypted) or None,
        "provider_contact_kind": opp.contact_kind,
        "exact_address": decrypt_contact(opp.exact_address_encrypted) or None,
        "source_url": decrypt_contact(opp.source_url_encrypted) or None,
        "bedrooms": facts.get("bedrooms"), "bathrooms": facts.get("bathrooms"),
        "square_feet": facts.get("square_feet"), "year_built": facts.get("year_built"),
        "days_on_market": facts.get("days_on_market"), "image_urls": facts.get("image_urls") or [],
    }
    far = datetime.now(timezone.utc) + timedelta(days=3650)
    return invites.Room(opp.source_id, _room_key(opp.dedupe_hash, f"opp:{opp.id}"), data, opp.discovered_at, far)


def _room_from_pending(row: ExternalPendingInterest) -> invites.Room | None:
    try:
        card, cand, opp_id = open_handle(row.payload_encrypted or "")
    except HandleInvalid:
        return None
    if cand is None:
        return None  # a placeholder card has no source record to look anything up from
    data = asdict(cand)
    data["image_urls"] = list(cand.image_urls)
    return invites.Room(cand.source_id, _room_key(cand.dedupe_hash, f"pending:{row.id}"), data, row.created_at, row.expires_at)


def _customer_of(user: UserAccount | None) -> dict[str, Any]:
    if user is None:
        return {"name": None, "email": None, "phone": None, "user_id": None}
    return {"name": user.full_name, "email": user.email, "phone": user.phone or None, "user_id": user.id}


def load_interests(db: Session, *, limit: int = 100, now: datetime | None = None) -> list[Interest]:
    now = now or datetime.now(timezone.utc)
    out: list[Interest] = []

    opps = db.scalars(
        select(ExternalOpportunity)
        # A lead suppressed by a report stays hidden; a room the source withdrew stays listed so the customer can be told.
        .where(ExternalOpportunity.discovered_by_user_id.isnot(None),
               or_(ExternalOpportunity.status != "BLOCKED", ExternalOpportunity.listing_status == "INACTIVE"))
        .order_by(ExternalOpportunity.discovered_at.desc(), ExternalOpportunity.id.desc())
        .limit(limit)
    ).all()
    for opp in opps:
        po = opp.outreach_attempts[-1] if opp.outreach_attempts else None
        consent = dict(po.consent_record or {}) if po else {}
        out.append(Interest(
            key=f"opp-{opp.id}", stage=REQUESTED if po else SIGNED_UP, created_at=(po.requested_at if po else opp.discovered_at),
            customer=_customer_of(db.get(UserAccount, opp.discovered_by_user_id)),
            consent={k: consent.get(k) for k in ("message", "consent_fields", "lead_details") if consent.get(k)},
            room=_room_from_opportunity(opp), opp=opp, outreach_status=po.outreach_status if po else None,
        ))

    pendings = db.scalars(
        select(ExternalPendingInterest)
        .where(ExternalPendingInterest.claimed_at.is_(None), ExternalPendingInterest.expires_at > now,
               ExternalPendingInterest.payload_encrypted.isnot(None))
        .order_by(ExternalPendingInterest.created_at.desc(), ExternalPendingInterest.id.desc())
        .limit(limit)
    ).all()
    for row in pendings:
        room = _room_from_pending(row)
        if room is None:
            continue
        out.append(Interest(
            key=f"pending-{row.id}", stage=WAITING_SIGNUP, created_at=row.created_at,
            customer={"name": None, "email": decrypt_text(row.email_encrypted) if row.email_encrypted else None,
                      "phone": decrypt_text(row.phone_encrypted) if row.phone_encrypted else None, "user_id": None},
            consent={}, room=room, pending=row,
        ))

    out.sort(key=lambda i: i.created_at, reverse=True)
    return out[:limit]


def find_interest(db: Session, key: str, *, now: datetime | None = None) -> Interest | None:
    kind, _, raw = (key or "").partition("-")
    if not raw.isdigit():
        return None
    if kind == "opp":
        opp = db.get(ExternalOpportunity, int(raw))
        if opp is None or opp.discovered_by_user_id is None:
            return None
        po = opp.outreach_attempts[-1] if opp.outreach_attempts else None
        consent = dict(po.consent_record or {}) if po else {}
        return Interest(
            key=key, stage=REQUESTED if po else SIGNED_UP, created_at=(po.requested_at if po else opp.discovered_at),
            customer=_customer_of(db.get(UserAccount, opp.discovered_by_user_id)),
            consent={k: consent.get(k) for k in ("message", "consent_fields", "lead_details") if consent.get(k)},
            room=_room_from_opportunity(opp), opp=opp, outreach_status=po.outreach_status if po else None,
        )
    if kind == "pending":
        row = db.get(ExternalPendingInterest, int(raw))
        now = now or datetime.now(timezone.utc)
        if row is None or row.claimed_at is not None or row.expires_at <= now:
            return None
        room = _room_from_pending(row)
        if room is None:
            return None
        return Interest(
            key=key, stage=WAITING_SIGNUP, created_at=row.created_at,
            customer={"name": None, "email": decrypt_text(row.email_encrypted) if row.email_encrypted else None,
                      "phone": decrypt_text(row.phone_encrypted) if row.phone_encrypted else None, "user_id": None},
            consent={}, room=room, pending=row,
        )
    return None


# -- the owner ----------------------------------------------------------------------------------

def owner_state(db: Session, interest: Interest) -> dict[str, Any]:
    """What we hold about the owner of this room: the owner if found, and whether we have asked at all."""
    row = owners._row(db, interest.room.source_id, interest.room.external_id)
    owner = owners.load_owner(db, interest.room.external_id, source_id=interest.room.source_id)
    return {
        "checked": row is not None and row.expires_at > datetime.now(timezone.utc),
        "owner": None if owner is None else {
            "names": list(owner.names), "owner_type": owner.owner_type, "mailing_address": owner.mailing_address,
            "owner_occupied": owner.owner_occupied, "fetched_at": owner.fetched_at,
        },
    }


def lookup_info() -> dict[str, Any]:
    """Whether owner lookups are on, and how much of the month's source allowance the app has used."""
    return {
        "enabled": bool(settings.rentcast_owner_lookup_enabled and settings.rentcast_api_key),
        "used": source_budget.used(owners.SOURCE_ID),
        "cap": settings.rentcast_monthly_request_cap,
    }


def look_up_owner(db: Session, interest: Interest) -> owners.OwnerLookupResult:
    """Ask for the owner of this room's address (one request), unless an answer is already stored."""
    if interest.room.source_id != owners.SOURCE_ID:
        return owners.OwnerLookupResult(owners.NOT_ALLOWED, reasons=("Owner lookup is only available for RentCast rooms",))
    return owners.lookup_owner(
        db, external_id=interest.room.external_id, address=interest.room.get("exact_address"),
    )


# -- the letter ---------------------------------------------------------------------------------

def _address_hash(mailing_address: str) -> str:
    return hashlib.sha256(("addr:" + " ".join(mailing_address.lower().split())).encode()).hexdigest()


def letter_eligibility(db: Session, interest: Interest, now: datetime | None = None) -> list[str]:
    """Every reason a letter to this room's owner cannot be produced now (empty = it can)."""
    now = now or datetime.now(timezone.utc)
    room = interest.room
    reasons: list[str] = []
    if not is_enabled(db, OUTREACH_FLAG):
        reasons.append("Provider outreach is switched off")
    rule = registry.get(room.source_id)
    market = room.get("country")
    if not rule:
        reasons.append("The source is not active in the Source Rights Registry")
    else:
        reasons += [invites.BLOCKER_TEXT.get(b, f"Source rule: {b}")
                    for b in evaluate_use(rule, purpose=CONTACT_OUTREACH, market=market)]
        if not rule.get("contact_extraction_permitted"):
            reasons.append("The source does not allow contact details to be used")
        if POST_CHANNEL not in (rule.get("outreach_channels") or []):
            reasons.append("Post (a letter) is not a permitted channel for this source")
    if not outreach_channel_allowed(db, market, POST_CHANNEL):
        reasons.append(f"No approved Market Legal Pack allows post (a letter) in {market or 'this market'}")
    state = owner_state(db, interest)
    owner = state["owner"]
    if owner is None:
        reasons.append("No owner is stored for this room yet")
    elif not owner["mailing_address"] or not owner["names"]:
        reasons.append("The owner record has no mailing address to write to")
    else:
        h = _address_hash(owner["mailing_address"])
        if db.scalar(select(ProviderSuppression.id).where(or_(ProviderSuppression.contact_hash == h,
                                                              ProviderSuppression.source_id == room.source_id)).limit(1)) is not None:
            reasons.append("This owner has opted out of contact")
    recent = invites._recent_invitation(db, room.source_id, room.external_id, now)
    if recent is not None and recent.status == LETTER_STATUS:
        reasons.append(f"A letter was already prepared on {recent.sent_at.date().isoformat()}")
    return list(dict.fromkeys(reasons))


def _letter_lines(db: Session, interest: Interest, owner: dict[str, Any], link: str, opt_out_link: str) -> dict[str, Any]:
    inv, words = invites.build_invitation(db, interest.room, cta_url=link, opt_out_url=opt_out_link)
    names = ", ".join(owner["names"])
    body = [line.replace("Opt out here:", "To opt out, visit:") for line in inv.body_lines]  # a letter has no click
    return {
        "addressee": [names, *[p.strip() for p in str(owner["mailing_address"]).split(",") if p.strip()]],
        "salutation": f"Dear {names},",
        "heading": inv.heading,
        "body_lines": body,
        "link_label": "See your options online:",
        "link_url": link,
        "opt_out_url": opt_out_link,
        "sender": words["entity"],
        "template_version": LETTER_VERSION,
    }


def letter_preview(db: Session, interest: Interest) -> dict[str, Any]:
    reasons = letter_eligibility(db, interest)
    owner = owner_state(db, interest)["owner"]
    letter = None
    if owner and owner["mailing_address"] and owner["names"]:
        letter = _letter_lines(db, interest, owner, "[personal link, created when the letter is prepared]",
                               "[personal opt-out link]")
    return {"can_prepare": not reasons, "blocked_reasons": reasons, "letter": letter}


def prepare_letter(
    db: Session, interest: Interest, *, admin_id: int, correlation_id: str = "", now: datetime | None = None
) -> dict[str, Any]:
    """Create the letter with the owner's own link and record it, so it is not prepared twice and an opt-out works.
    Raises invites.InviteBlocked (with the reasons) when any rule refuses."""
    now = now or datetime.now(timezone.utc)
    room = interest.room
    reasons = letter_eligibility(db, interest, now)
    if reasons:
        log_external_search_event(
            db, action="owner_letter.blocked", resource_type="external_listing", resource_id=room.external_id[:64],
            correlation_id=correlation_id, reason=f"admin:{admin_id};" + "|".join(reasons)[:400],
        )
        raise invites.InviteBlocked(reasons)
    owner = owner_state(db, interest)["owner"]
    s = invites.room_summary(room)
    _, words = invites.build_invitation(db, room, cta_url="")
    row = ExternalListingInvitation(
        source_id=room.source_id, external_id=room.external_id[:200], contact_hash=_address_hash(owner["mailing_address"]),
        status=LETTER_STATUS, template_version=LETTER_VERSION, area=s["area"][:200], room_type=s["room_type"][:80],
        rent_text=s["rent_text"][:80], sender_entity=words["entity"][:200], privacy_url=words["privacy_url"][:300],
        sent_by_admin_id=admin_id, sent_at=now,
    )
    db.add(row)
    db.flush()
    token = invites.make_token(row.id)
    letter = _letter_lines(db, interest, owner, invites.invite_url(token), invites.invite_url(token, opt_out=True))
    log_external_search_event(
        db, action="owner_letter.prepared", resource_type="external_listing", resource_id=room.external_id[:64],
        correlation_id=correlation_id, reason=f"admin:{admin_id};invitation:{row.id};template:{LETTER_VERSION}",
        after_state=LETTER_STATUS,
    )
    db.commit()
    return {"invitation_id": row.id, "letter": letter, "prepared_at": now.isoformat()}


# -- "cannot be reached": tell the customer, with ways forward ------------------------------------------------

UNREACHABLE = "UNREACHABLE"


class NotifyFailed(Exception):
    """The message to the customer could not be delivered; nothing was recorded, so it can be tried again."""


def customer_email(interest: Interest) -> str | None:
    email = (interest.customer.get("email") or "").strip()
    return email if "@" in email else None


def outcome_for(db: Session, interest: Interest) -> ExternalInterestOutcome | None:
    email = customer_email(interest)
    h = contact_hash(email) if email else None
    if not h:
        return None
    return db.scalar(
        select(ExternalInterestOutcome).where(
            ExternalInterestOutcome.room_key == interest.room.external_id[:80], ExternalInterestOutcome.email_hash == h
        )
    )


def unreachable_blockers(db: Session, interest: Interest) -> list[str]:
    """Reasons this entry cannot be marked "cannot be reached" now (empty = it can)."""
    reasons: list[str] = []
    if customer_email(interest) is None:
        reasons.append("The customer has no email address to tell")
    done = outcome_for(db, interest)
    if done is not None:
        reasons.append(f"The customer was already told on {done.decided_at.date().isoformat()}")
    sent = invites.last_invitation(db, interest.room.source_id, interest.room.external_id)
    if sent is not None and sent.status in ("SENT", "LETTER", "OPTED_OUT"):
        reasons.append("An invitation was already sent for this room, so it is not unreachable")
    return reasons


def _city_for_link(interest: Interest) -> str:
    """The bare city name. A stored opportunity keeps "Kingman AZ"; the website finds the stored rooms for a city by
    its bare name, so the link must use that, or following it would ask the source again."""
    parts = str(interest.room.get("city") or "").split()
    if len(parts) > 1 and re.fullmatch(r"[A-Z]{2}", parts[-1]):
        parts = parts[:-1]
    return " ".join(parts)


def unreachable_message(db: Session, interest: Interest) -> dict[str, Any]:
    """What the customer is told. Only the area, type and rent of the room: never the advertiser, owner or address."""
    s = invites.room_summary(interest.room)
    city = _city_for_link(interest)
    rent = f" at {s['rent_text']}" if s["rent_text"] else ""
    withdrawn = interest.opp is not None and interest.opp.listing_status == "INACTIVE"
    lines = [
        f"You showed interest in a {s['room_type'].lower()} in {s['area']}{rent}.",
        *(["The source of this listing has removed it, so the room is no longer available."] if withdrawn else [
            "We don't have contact details for the owner of this room yet, so we haven't been able to reach them."]),
        "Nothing about you was shared with the owner or with anyone else.",
        *([] if withdrawn else ["We can't confirm that the room is still available."]),
    ]
    if interest.pending is None:
        lines.append("Your request stays on file in your Zoiko Rooms account.")
    lines.append(
        f"In the meantime you can look at other rooms{' in ' + city if city else ''} on Zoiko Rooms, "
        "and save your search so we tell you when matching rooms appear."
    )
    if interest.pending is not None:
        lines.append("We no longer keep the email address and phone number you left for this request.")
    base = f"{settings.email_site_url}/find-a-room"
    return {
        "subject": "Zoiko Rooms: an update on the room you asked about",
        "heading": "This room is no longer available" if withdrawn else "We can't reach the owner of this room yet",
        "body_lines": lines,
        "cta_label": f"See rooms in {city}" if city else "See rooms",
        "cta_url": f"{base}?city={quote(city)}" if city else base,
        "to": customer_email(interest),
    }


def unreachable_preview(db: Session, interest: Interest) -> dict[str, Any]:
    reasons = unreachable_blockers(db, interest)
    return {**unreachable_message(db, interest), "can_send": not reasons, "blocked_reasons": reasons}


def mark_unreachable(
    db: Session, interest: Interest, *, admin_id: int, correlation_id: str = "", now: datetime | None = None
) -> dict[str, Any]:
    """Record that nobody could be reached about this room and tell the customer. Raises invites.InviteBlocked when a
    rule refuses, and NotifyFailed when the email could not be delivered (then nothing is recorded)."""
    from app.core.mailer import send_email
    from app.crud.notification import notify_user

    now = now or datetime.now(timezone.utc)
    reasons = unreachable_blockers(db, interest)
    if reasons:
        raise invites.InviteBlocked(reasons)
    msg = unreachable_message(db, interest)
    if not send_email(msg["to"], msg["subject"], heading=msg["heading"], body_lines=msg["body_lines"],
                      cta_label=msg["cta_label"], cta_url=msg["cta_url"]):
        raise NotifyFailed("The email to the customer could not be delivered. Nothing was recorded.")

    s = invites.room_summary(interest.room)
    db.add(ExternalInterestOutcome(
        room_key=interest.room.external_id[:80], email_hash=contact_hash(msg["to"]) or "", outcome=UNREACHABLE,
        area=s["area"][:200], room_type=s["room_type"][:80], decided_by_admin_id=admin_id, decided_at=now,
        notified_at=now, notify_status="SENT",
    ))
    if interest.opp is not None and interest.opp.outreach_attempts:
        po = interest.opp.outreach_attempts[-1]
        po.provider_response, po.provider_response_at = UNREACHABLE, now  # the customer's request page shows it
    if interest.customer.get("user_id"):
        notify_user(
            db, int(interest.customer["user_id"]), title="We can't reach the owner yet",
            message=f"We don't have contact details for the owner of the {s['room_type'].lower()} in {s['area']} yet. "
                    "Nothing was shared. Your request stays on file, and other rooms are on Find a Room.",
            notification_type="external_search.update",
            related_entity_type="external_opportunity", related_entity_id=str(interest.opp.id) if interest.opp else "",
        )
    if interest.pending is not None:
        wipe_pending(interest.pending, now)  # the details were only kept to carry this request on: it has ended
    log_external_search_event(
        db, action="external_interest.unreachable", resource_type="external_listing",
        resource_id=interest.room.external_id[:64], correlation_id=correlation_id, reason=f"admin:{admin_id};customer_told=true",
        after_state=UNREACHABLE,
    )
    db.commit()
    return {"status": UNREACHABLE, "notified_at": now.isoformat(), "to": msg["to"]}


# -- is the room available for rent? (ZR-EXT-DQ-001 SS5, SS8) ------------------------------------------------

AVAILABLE_CONFIRMED, UNAVAILABLE, ADVERTISED, AVAILABILITY_UNKNOWN = "CONFIRMED_BY_OWNER", "UNAVAILABLE", "ADVERTISED", "UNKNOWN"


def availability_view(interest: Interest, now: datetime | None = None) -> dict[str, Any]:
    """What we can honestly say about whether the room is available. A source's "active" listing, however recent, is
    only an advert: only the owner or provider can confirm availability, and that confirmation expires."""
    from app.services.external_inventory import effective_availability

    now = now or datetime.now(timezone.utc)
    room = interest.room
    days = room.get("days_on_market")
    seen = room.fetched_at
    opp = interest.opp
    checked = f" Checked with the source on {seen.date().isoformat()}." if isinstance(seen, datetime) else ""
    last_seen = (opp.source_last_seen_at if opp is not None else None)
    if isinstance(last_seen, datetime):
        checked += f" The source last saw it active on {last_seen.date().isoformat()}."
    listed = f" It has been listed for about {int(days)} day{'' if int(days) == 1 else 's'}." if isinstance(days, (int, float)) else ""
    if opp is not None:
        if opp.listing_status == "INACTIVE" or opp.room_availability == "UNAVAILABLE":
            return {"state": UNAVAILABLE, "text": "The source or the owner says this room is no longer available."}
        confirmed = effective_availability(opp.room_availability, opp.availability_confirmed_at,
                                           settings.external_availability_confirmation_ttl_seconds, now)
        if confirmed == "VERIFIED_AVAILABLE":
            return {"state": AVAILABLE_CONFIRMED, "text": "The owner recently confirmed this room is available. Confirm again before going further."}
    return {
        "state": ADVERTISED,
        "text": ("The source lists this room as active, but that does not mean it is available to rent." + listed + checked +
                 " Only the owner can confirm that it is available."),
    }


# -- is the room's location genuine? (ZR-EXT-DQ-001 SS7.1) ----------------------------------------------------

GENUINE, NOT_GENUINE, ADDRESS_FOUND, CANNOT_CONFIRM, NOT_CHECKED = (
    "GENUINE", "NOT_GENUINE", "ADDRESS_FOUND", "CANNOT_CONFIRM", "NOT_CHECKED")

_REASON_TEXT = {
    "HOUSE_NUMBER_MISMATCH": "the house number does not match the map",
    "COUNTRY_MISMATCH": "the address is in a different country from the market",
    "GEOCODE_NOT_FOUND": "the address could not be found on the map",
    "COORDINATE_MISMATCH": "the source's own coordinates are far from where the address is",
    "COORDINATES_INVALID": "the source's coordinates are not valid",
    "NO_ADDRESS": "the source gave no address",
    "LOCATION_UNIT_AMBIGUOUS": "it is a building with many units and no unit is given",
    "LOCATION_AREA_ONLY": "only an area was given, not a street address",
    "POSTAL_CENTROID": "the map could only place it at the middle of the area",
    "STREET_LEVEL_ONLY": "the map could only place it on the street, not the building",
    "GEOCODE_AMBIGUOUS": "the map found more than one possible match",
    "GEOCODER_UNAVAILABLE": "the map service could not be used right now: it is unreachable, or its key, billing or enabled APIs are refusing the request (check the Google Maps settings)",
    "GEOCODER_ERROR": "the map service returned an error",
}


def _because(reasons: list[str]) -> str:
    texts = [_REASON_TEXT.get(r, r.replace("_", " ").lower()) for r in reasons if r not in ("LOCATION_UNCONFIRMED", "NO_PROVIDER_LINKED_EVIDENCE", "NO_GEOCODE")]
    return "; ".join(dict.fromkeys(texts))


def verdict_for(state: str, reasons: list[str], *, saved: bool = True) -> dict[str, Any]:
    """Plain-language answer to "is the location genuine?" from the stored location state.

    Product decision: the admin's answer is based on the address check against the map (Google): an address that
    matches at building level is a real, available address, so the location is genuine. A provider's own proof is a
    stronger, separate level that the public "verified" label still needs (the trust state is unchanged)."""
    if state == "CORROBORATED":
        return {"verdict": GENUINE, "text": "Location is genuine: the address matches the map and the provider has confirmed it.", "saved": saved}
    if state == "GEOCODED_ONLY":
        return {"verdict": GENUINE, "text": "Location is genuine: the address exists on the map (building level). The provider has not confirmed the room itself yet.", "saved": saved}
    if state in ("FAILED", "DISPUTED"):
        why = _because(reasons)
        return {"verdict": NOT_GENUINE, "text": "Location is not genuine" + (f": {why}." if why else "."), "saved": saved}
    if state == "UNRESOLVED":
        why = _because(reasons)
        return {"verdict": CANNOT_CONFIRM, "text": "Cannot confirm the location" + (f": {why}." if why else "."), "saved": saved}
    return {"verdict": NOT_CHECKED, "text": "The location has not been checked yet.", "saved": saved}


def location_verdict(db: Session, interest: Interest) -> dict[str, Any]:
    """The saved location answer for this entry. A customer who has not signed up yet has no stored candidate, so
    there is nothing saved until a check is run (and a check for them is not saved)."""
    from app.services import external_location_verification as locv

    if interest.opp is None:
        return verdict_for("UNREVIEWED", [], saved=False)
    state, reasons = locv.location_state(db, interest.opp)
    return verdict_for(state, reasons)


def check_location(db: Session, interest: Interest, *, actor: str) -> dict[str, Any]:
    """Run the map check now (one map request). For a signed-up customer it is saved as evidence; for one who has not
    signed up it is shown but not saved."""
    from app.services import external_location_verification as locv

    if interest.opp is not None:
        locv.verify_geocode(db, interest.opp, actor=actor)
        return location_verdict(db, interest)
    room = interest.room
    point = None
    lat, lon = room.get("latitude"), room.get("longitude")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and not isinstance(lat, bool):
        point = (float(lat), float(lon))
    from app.services.location import country_for_jurisdiction

    market = str(room.get("country") or "")
    outcome = locv.evaluate_geocode(
        room.get("exact_address"), country_code=country_for_jurisdiction(market) or market, source_point=point,
        geocoder=locv._default_geocoder, outlier_meters=int(settings.external_location_outlier_meters),
    )
    if outcome.result == locv.PASS and outcome.match == "EXACT":
        state = locv.GEOCODED_ONLY
    elif outcome.result in (locv.FAIL, locv.CONFLICT):
        state = locv.FAILED if outcome.result == locv.FAIL else locv.DISPUTED
    else:
        state = locv.UNRESOLVED
    return verdict_for(state, outcome.reasons, saved=False)


# -- ask the source again about this one room ------------------------------------------------------------------

_RECHECK_TEXT = {
    "ACTIVE": "The source still lists this room as active. That only means it has not been removed: the owner still has to confirm it is available.",
    "INACTIVE": "The source has removed this listing, so the room is no longer available. It has been taken down.",
    "NOT_FOUND": "The source did not recognise this listing, so nothing is known about it and nothing was changed. (A removed listing normally still shows as inactive.)",
    "DISABLED": "Checking with the source is switched off.",
    "NOT_CONFIGURED": "No source key is set, so nothing was checked.",
    "NOT_ALLOWED": "The source rights do not allow this check right now, so nothing was checked.",
    "BUDGET_EXHAUSTED": "This month's source allowance is used up, so nothing was checked.",
    "SOURCE_UNAVAILABLE": "The source is not answering right now. Nothing was changed; try again later.",
    "ERROR": "The source did not give a usable answer. Nothing was changed.",
    "WRONG_SOURCE": "Only RentCast rooms can be checked this way.",
}


def recheck_source(db: Session, interest: Interest, *, now: datetime | None = None, client: Any = None) -> dict[str, Any]:
    """Ask the source about this room now (one request). A removed room is taken down. For a customer who has not
    signed up there is no candidate to update, so the stored search copy is purged and the answer is not saved."""
    from app.services import external_source_recheck as rc

    now = now or datetime.now(timezone.utc)
    room = interest.room
    if room.source_id != rc.SOURCE_ID:
        result = rc.RecheckResult(rc.WRONG_SOURCE)
    else:
        result = rc.fetch_status(room.external_id, client=client, now=now)
    saved = True
    if result.gone:
        if interest.opp is not None:
            rc.apply_to_opportunity(db, interest.opp, result, now)
        else:
            rc.purge_stored_copy(db, room.source_id, room.external_id)
            saved = False
    elif result.status == rc.ACTIVE and interest.opp is not None:
        rc.apply_to_opportunity(db, interest.opp, result, now)
    elif result.status == rc.ACTIVE:
        saved = False
    availability = availability_view(interest, now)
    if result.gone and interest.opp is None:
        availability = {"state": UNAVAILABLE, "text": _RECHECK_TEXT[result.status]}
    return {
        "status": result.status, "request_made": result.request_made, "text": _RECHECK_TEXT.get(result.status, _RECHECK_TEXT["ERROR"]),
        "saved": saved, "availability": availability,
        "last_seen_at": result.last_seen_at.isoformat() if result.last_seen_at else None,
        "removed_at": result.removed_at.isoformat() if result.removed_at else None,
    }
