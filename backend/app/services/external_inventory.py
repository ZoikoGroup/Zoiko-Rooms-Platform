"""Room-level inventory rules for external candidates (ZR-EXT-API-001 SS4.1, SS7.2, SS7.3).

Pure functions, no I/O. They answer three questions the rest of the external flow
must not guess at:

* what kind of inventory is this (a room, a bed space, or a whole property)?
* how fresh is it, and may it be called "real-time"?
* are two feed records the same physical listing?

A property record is never a room. ``bedrooms=4`` does not mean four rentable
rooms (SR-04): whole-unit advertisements are classified WHOLE_UNIT, or UNKNOWN
when nothing says what they are, until an authorised source asserts room-level
inventory.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

ROOM, BED_SPACE, SHARED_ROOM, WHOLE_UNIT, UNKNOWN = "ROOM", "BED_SPACE", "SHARED_ROOM", "WHOLE_UNIT", "UNKNOWN"
SCOPES = (ROOM, BED_SPACE, SHARED_ROOM, WHOLE_UNIT, UNKNOWN)
ROOM_SCOPES = frozenset({ROOM, BED_SPACE, SHARED_ROOM})

# A source's own assertion is trusted only for sources registered as carrying
# room/unit-level records (includes_room_unit_records).
_BED = re.compile(r"\b(bed ?space|bedspace|bed in|dorm(?:itory)?|hostel|pg bed|capsule)\b", re.I)
_SHARED = re.compile(r"\b(shared (?:room|bedroom)|twin (?:room|share)|room share)\b", re.I)
_ROOM = re.compile(
    r"\b(room|rooms|single room|double room|private room|en-?suite|box room|flat ?share|house ?share|"
    r"co-?living|lodger|student room|room to (?:rent|let))\b",
    re.I,
)
# "living room", "dining room" etc. are parts of a property, not a room to rent.
_NOT_A_LETTABLE_ROOM = re.compile(r"\b(living|dining|bath|show|store|board|class|sitting|utility)\s*room", re.I)
_WHOLE = re.compile(
    r"\b(apartment|condo(?:minium)?|single[- ]family|multi[- ]family|townhouse|town house|house|villa|"
    r"studio|flat|unit|bungalow|duplex|maisonette|cottage|loft|penthouse|manufactured|\d+ ?bhk|\d+ ?bed(?:room)?s?)\b",
    re.I,
)


def classify_scope(
    room_type: str | None,
    bedrooms: int | None = None,
    *,
    asserted: str | None = None,
    source_has_room_records: bool = False,
) -> str:
    """Return one of SCOPES. ``bedrooms`` alone never produces a room scope."""
    if asserted:
        value = str(asserted).strip().upper()
        if value in SCOPES:
            if value in ROOM_SCOPES and not source_has_room_records:
                pass  # a room-level claim from a source not registered for rooms is ignored
            else:
                return value
    text = (room_type or "").replace("_", " ").strip()  # PRIVATE_ROOM, SINGLE_FAMILY style enums
    if text:
        # Order matters: "room in a house" is a room, not a house.
        if _BED.search(text):
            return BED_SPACE
        if _SHARED.search(text):
            return SHARED_ROOM
        if _ROOM.search(text) and not _NOT_A_LETTABLE_ROOM.search(text):
            return ROOM
        if _WHOLE.search(text):
            return WHOLE_UNIT
    return UNKNOWN


def is_room_level(scope: str | None) -> bool:
    return scope in ROOM_SCOPES


# --- freshness and readiness (SS7.3) -----------------------------------------

LIVE_API_ACCESS = "LIVE_API_ACCESS"
CURRENT_LISTING = "CURRENT_LISTING"
ROOM_CONFIRMED_AVAILABLE = "ROOM_CONFIRMED_AVAILABLE"
PROVIDER_CONTACT_AVAILABLE = "PROVIDER_CONTACT_AVAILABLE"
BOOKABLE = "BOOKABLE"  # never reachable from external discovery alone

# Used only when a source has no agreed window: a week-old advertisement is not "current".
DEFAULT_MAX_AGE_SECONDS = 7 * 24 * 3600
# Pilot objective from SS7.3: first-party/webhook updates within 15 minutes.
REAL_TIME_SECONDS = 15 * 60


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def age_seconds(last_seen_at: datetime | None, now: datetime | None = None) -> float | None:
    seen = _aware(last_seen_at)
    if seen is None:
        return None
    return ((now or datetime.now(timezone.utc)) - seen).total_seconds()


def is_current(last_seen_at: datetime | None, max_age_seconds: int | None, now: datetime | None = None) -> bool:
    """Known timestamp inside the agreed window. An unknown timestamp is not current."""
    age = age_seconds(last_seen_at, now)
    if age is None:
        return False
    return age <= (max_age_seconds or DEFAULT_MAX_AGE_SECONDS)


def effective_availability(
    room_availability: str | None,
    confirmed_at: datetime | None,
    ttl_seconds: int,
    now: datetime | None = None,
) -> str:
    """The availability a reader may rely on right now (ZR-EXT-DQ-001 SS8.1).

    A provider's "available" confirmation is short-lived. Past ``ttl_seconds`` (or with no recorded time) it is
    EXPIRED, which readers treat as "availability not confirmed". Every other state is returned unchanged;
    a recent lastSeenDate or an Active source flag never upgrades UNCONFIRMED."""
    value = (room_availability or "UNCONFIRMED").upper()
    if value != "VERIFIED_AVAILABLE":
        return value
    age = age_seconds(confirmed_at, now)
    if age is None or age < 0 or age > max(int(ttl_seconds), 0):
        return "EXPIRED"
    return value


def source_has_live_access(rule: dict) -> bool:
    """LIVE_API_ACCESS: production endpoint proven with real (non-fixture) records and
    a recorded licence. A key or a 200 alone is not enough (SR-05)."""
    return bool(rule.get("licence_id")) and rule.get("live_verified_at") is not None


def readiness(
    *,
    rule: dict,
    listing_status: str | None,
    last_seen_at: datetime | None,
    room_availability: str | None,
    scope: str | None,
    contact_present: bool,
    outreach_route_approved: bool,
    now: datetime | None = None,
) -> list[str]:
    """Every readiness level a candidate has genuinely reached, in order. BOOKABLE is
    never returned: external discovery alone never implies bookability."""
    reached: list[str] = []
    if source_has_live_access(rule):
        reached.append(LIVE_API_ACCESS)
    if listing_status == "ACTIVE" and is_current(last_seen_at, rule.get("max_acceptable_age_seconds"), now):
        reached.append(CURRENT_LISTING)
    if room_availability == "VERIFIED_AVAILABLE" and is_room_level(scope):
        reached.append(ROOM_CONFIRMED_AVAILABLE)
    if contact_present and outreach_route_approved:
        reached.append(PROVIDER_CONTACT_AVAILABLE)
    return reached


def may_label_real_time(*, has_event_feed: bool, last_seen_at: datetime | None, now: datetime | None = None) -> bool:
    """A polled or daily-indexed feed is never "real-time". Only a source that pushes
    signed change events AND was heard from inside the pilot window may say so."""
    age = age_seconds(last_seen_at, now)
    return has_event_feed and age is not None and age <= REAL_TIME_SECONDS


def freshness_label(*, has_event_feed: bool, last_seen_at: datetime | None, now: datetime | None = None) -> str:
    if may_label_real_time(has_event_feed=has_event_feed, last_seen_at=last_seen_at, now=now):
        return "Live"
    seen = _aware(last_seen_at)
    return f"Last checked {seen.strftime('%d %b %Y %H:%M UTC')}" if seen else "Last checked time unknown"


# --- duplicates across feeds (SR-11) -----------------------------------------

_ABBREV = {
    "street": "st", "road": "rd", "avenue": "ave", "lane": "ln", "drive": "dr", "court": "ct",
    "place": "pl", "boulevard": "blvd", "terrace": "ter", "square": "sq", "close": "cl",
}


def normalise_address(address: str | None) -> str:
    text = re.sub(r"[^a-z0-9 ]", " ", (address or "").lower())
    words = [_ABBREV.get(w, w) for w in text.split()]
    return " ".join(words)


def canonical_key(address: str | None, *, scope: str | None, price_minor: int | None, room_type: str | None = None) -> str | None:
    """Same normalised address, scope, rent and room label = the same listing seen through
    two feeds. Several rooms in one house differ by rent or label, so they stay separate.
    No address means no key: nothing is merged on a guess."""
    addr = normalise_address(address)
    if not addr:
        return None
    raw = "|".join((addr, scope or UNKNOWN, str(price_minor or ""), (room_type or "").strip().lower()))
    return hashlib.sha256(raw.encode()).hexdigest()
