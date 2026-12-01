"""On-demand owner lookup for an external listing (RentCast ``/v1/properties``).

A rental-listings response carries no owner, only the listing agent. RentCast's property-records endpoint
does carry one (``owner.names``, ``owner.type``, ``owner.mailingAddress``, ``ownerOccupied``) when it has a
record for the address. This module asks for ONE address at a time, stores the answer encrypted, and
remembers "no owner on record" so the same address is never requested (and billed) twice before it expires.

Fails closed, in this order, and never raises into a caller:

* switched off (``rentcast_owner_lookup_enabled``, default False) or no API key -> nothing is sent;
* the Source Rights Registry row must be usable, not on kill switch, allow caching and contact extraction;
* a stored, unexpired answer is reused with no request;
* the monthly request cap (``source_budget``) is shared with listing searches and is never exceeded;
* a record RentCast returns for a different house or zip is discarded, so an owner is never attached to the
  wrong property.

Owner names and mailing addresses are personal data. They are never put on a card, sent to a renter or the
assistant, or logged; only ``load_owner`` returns them, to server-side code that has a reason to read them.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.field_encryption import decrypt_text, encrypt_text
from app.models.external_search import ExternalOwnerRecord
from app.services import source_budget
from app.services.source_licence import CACHE, evaluate_use
from app.services.source_rights_registry import registry

logger = logging.getLogger(__name__)

SOURCE_ID = "rentcast"

# Result statuses.
FOUND, NOT_FOUND = "FOUND", "NOT_FOUND"  # a request was made
CACHED_FOUND, CACHED_NOT_FOUND = "CACHED_FOUND", "CACHED_NOT_FOUND"  # no request: a stored answer
DISABLED, NOT_CONFIGURED, NO_ADDRESS = "DISABLED", "NOT_CONFIGURED", "NO_ADDRESS"
NOT_ALLOWED, BUDGET_EXHAUSTED, ERROR = "NOT_ALLOWED", "BUDGET_EXHAUSTED", "ERROR"
REQUEST_MADE = frozenset({FOUND, NOT_FOUND})


@dataclass(frozen=True)
class OwnerDetails:
    names: tuple[str, ...] = ()
    owner_type: str | None = None  # "Individual" | "Organization"
    mailing_address: str | None = None
    owner_occupied: bool | None = None
    fetched_at: str | None = None


@dataclass(frozen=True)
class OwnerLookupResult:
    status: str
    owner: OwnerDetails | None = None
    reasons: tuple[str, ...] = ()

    @property
    def request_made(self) -> bool:
        return self.status in REQUEST_MADE


def address_hash(address: str) -> str:
    return hashlib.sha256(" ".join(address.lower().split()).encode()).hexdigest()


_HOUSE_NUMBER = re.compile(r"^\s*(\d+[a-z]?)\b", re.IGNORECASE)
_ZIP = re.compile(r"\b(\d{5})(?:-\d{4})?\b")


def _same_place(requested: str, record: dict[str, Any]) -> bool:
    """True when RentCast's record is for the house and zip we asked about (unit text may differ)."""
    got = str(record.get("formattedAddress") or record.get("addressLine1") or "")
    want_no, got_no = _HOUSE_NUMBER.match(requested), _HOUSE_NUMBER.match(got)
    if not want_no or not got_no or want_no.group(1).lower() != got_no.group(1).lower():
        return False
    want_zip = _ZIP.findall(requested)
    got_zip = str(record.get("zipCode") or "") or ((_ZIP.findall(got) or [""])[-1])
    return not want_zip or not got_zip or want_zip[-1] == got_zip[:5]


def room_key(dedupe_hash: str | None, fallback: str = "") -> str:
    """The key a room's owner answer is stored under: the same for the website, the admin and any customer, so one
    answer serves them all. Built from the room's own stable hash (source + listing id)."""
    return f"room:{dedupe_hash[:40]}" if dedupe_hash else fallback


_UNIT_WORDS = re.compile(r"\b(apartment|apt|unit|suite|ste|number|no)\b\.?", re.IGNORECASE)


def address_key(text: str | None) -> str:
    """An address reduced to a comparable form, so "Apt 417", "Unit 417" and "# 417" all match: lower case, no
    punctuation, no unit words. Used to match a source room to its property record."""
    value = _UNIT_WORDS.sub(" ", (text or "").lower().replace("#", " "))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


def zip_of(address: str | None) -> str | None:
    found = _ZIP.findall(address or "")
    return found[-1] if found else None


def match_record(records: list[dict[str, Any]], address: str, listing_id: str = "") -> dict[str, Any] | None:
    """The property record for this exact address (unit included), or None. The record's own address is compared;
    its id is used when it carries the same address text as the listing id."""
    want = address_key(address)
    want_id = address_key(listing_id.replace("-", " ")) if listing_id else ""
    for rec in records:
        if not isinstance(rec, dict):
            continue
        if want and address_key(str(rec.get("formattedAddress") or "")) == want:
            return rec
        if want_id and address_key(str(rec.get("id") or "").replace("-", " ")) == want_id:
            return rec
    return None


def zip_checked(db: Session, zip_code: str, now: datetime | None = None) -> bool:
    """True when this zip's property records were already fetched and matched within the last 30 days."""
    row = _row(db, SOURCE_ID, f"zip:{zip_code}")
    return row is not None and row.expires_at > (now or datetime.now(timezone.utc))


def mark_zip_checked(db: Session, zip_code: str, now: datetime | None = None) -> None:
    _store(db, f"zip:{zip_code}", zip_code, None, now or datetime.now(timezone.utc))


def fetch_zip(
    db: Session, zip_code: str, *, client: httpx.Client | None = None, now: datetime | None = None
) -> list[dict[str, Any]] | None:
    """The property records for one zip code (up to 500) in ONE request, or None when no request could be made.

    Cheaper than one request per room, but a very dense zip code can hold more than 500 records, so a room may be
    absent from the answer; callers must treat "absent" as "unknown", never as "has no owner". Fails closed like
    ``lookup_owner``: switched off, no key, source rights, and the monthly cap are all checked first."""
    now = now or datetime.now(timezone.utc)
    if not settings.rentcast_owner_lookup_enabled or not settings.rentcast_api_key or _blockers():
        return None
    if not re.fullmatch(r"\d{5}", zip_code or ""):
        return None
    if not source_budget.try_consume(SOURCE_ID, settings.rentcast_monthly_request_cap, now):
        return None
    own_client = client is None
    http = client or httpx.Client(timeout=30.0)
    try:
        res = http.get(
            settings.rentcast_properties_url,
            params={"zipCode": zip_code, "limit": 500},
            headers={"X-Api-Key": settings.rentcast_api_key, "Accept": "application/json"},
        )
        if res.status_code == 404:
            return []
        res.raise_for_status()
        body = res.json()
        return [r for r in (body if isinstance(body, list) else [body]) if isinstance(r, dict)]
    except Exception as exc:  # noqa: BLE001 - a failed check must never break a search; nothing personal is logged
        logger.warning("zip property check failed for %s: %s", SOURCE_ID, type(exc).__name__)
        return None
    finally:
        if own_client:
            http.close()


def _clean(text: Any, limit: int = 200) -> str | None:
    value = " ".join(str(text).split()) if text is not None else ""
    return value[:limit] or None


def _parse_owner(record: dict[str, Any]) -> OwnerDetails | None:
    owner = record.get("owner")
    if not isinstance(owner, dict):
        return None
    names = tuple(n for n in (_clean(x) for x in (owner.get("names") or []) if isinstance(x, (str, int))) if n)[:6]
    mailing = owner.get("mailingAddress")
    mailing_text = _clean(mailing.get("formattedAddress")) if isinstance(mailing, dict) else None
    if not names and not mailing_text:
        return None
    kind = owner.get("type")
    occupied = record.get("ownerOccupied")
    return OwnerDetails(
        names=names,
        owner_type=kind if kind in ("Individual", "Organization") else None,
        mailing_address=mailing_text,
        owner_occupied=occupied if isinstance(occupied, bool) else None,
    )


def _blockers() -> list[str]:
    rule = registry.get(SOURCE_ID)
    reasons = evaluate_use(rule, purpose=CACHE)
    if rule is not None and not rule.get("contact_extraction_permitted"):
        reasons.append("CONTACT_EXTRACTION_NOT_PERMITTED")
    return reasons


def _ttl_days() -> int:
    days = max(settings.external_owner_cache_days, 1)
    rule = registry.get(SOURCE_ID) or {}
    retention = rule.get("retention_days")
    return min(days, int(retention)) if retention else days


def _row(db: Session, source_id: str, external_id: str) -> ExternalOwnerRecord | None:
    return db.scalar(
        select(ExternalOwnerRecord).where(
            ExternalOwnerRecord.source_id == source_id, ExternalOwnerRecord.external_id == external_id[:200]
        )
    )


def _decode(row: ExternalOwnerRecord) -> OwnerDetails | None:
    if not row.owner_found or not row.payload_encrypted:
        return None
    data = json.loads(decrypt_text(row.payload_encrypted))
    return OwnerDetails(
        names=tuple(data.get("names") or ()), owner_type=data.get("owner_type"),
        mailing_address=data.get("mailing_address"), owner_occupied=data.get("owner_occupied"),
        fetched_at=row.fetched_at.isoformat(),
    )


def load_owner(db: Session, external_id: str, *, source_id: str = SOURCE_ID, now: datetime | None = None) -> OwnerDetails | None:
    """The stored owner for a listing, or None (never looked up, expired, or no owner on record)."""
    row = _row(db, source_id, external_id)
    if row is None or row.expires_at <= (now or datetime.now(timezone.utc)):
        return None
    return _decode(row)


def _store(
    db: Session, external_id: str, address: str, owner: OwnerDetails | None, now: datetime
) -> None:
    db.execute(delete(ExternalOwnerRecord).where(ExternalOwnerRecord.expires_at <= now))
    payload = None
    if owner is not None:
        payload = encrypt_text(json.dumps({
            "names": list(owner.names), "owner_type": owner.owner_type,
            "mailing_address": owner.mailing_address, "owner_occupied": owner.owner_occupied,
        }))
    row = _row(db, SOURCE_ID, external_id)
    if row is None:
        row = ExternalOwnerRecord(source_id=SOURCE_ID, external_id=external_id[:200])
        db.add(row)
    row.address_hash = address_hash(address)
    row.owner_found = owner is not None
    row.payload_encrypted = payload
    row.fetched_at = now
    row.expires_at = now + timedelta(days=_ttl_days())
    db.commit()


def cached_listing_address(db: Session, external_id: str, *, source_id: str = SOURCE_ID) -> str | None:
    """The exact address held (encrypted) in the listing cache for a room, so a lookup needs no other input."""
    from app.models.external_search import ExternalListingCache

    for row in db.scalars(
        select(ExternalListingCache).where(
            ExternalListingCache.source_id == source_id, ExternalListingCache.external_id == external_id[:200]
        )
    ):
        if row.payload_encrypted:
            return _clean(json.loads(decrypt_text(row.payload_encrypted)).get("exact_address"), 300)
    return None


def lookup_owner(
    db: Session,
    *,
    external_id: str,
    address: str | None,
    client: httpx.Client | None = None,
    now: datetime | None = None,
) -> OwnerLookupResult:
    """Owner details for one RentCast listing. Makes at most one request, and none when it can avoid it."""
    now = now or datetime.now(timezone.utc)
    if not settings.rentcast_owner_lookup_enabled:
        return OwnerLookupResult(DISABLED)
    if not settings.rentcast_api_key:
        return OwnerLookupResult(NOT_CONFIGURED)
    address = _clean(address, 300)
    if not address or not external_id:
        return OwnerLookupResult(NO_ADDRESS)
    blockers = _blockers()
    if blockers:
        return OwnerLookupResult(NOT_ALLOWED, reasons=tuple(blockers))

    row = _row(db, SOURCE_ID, external_id)
    if row is not None and row.expires_at > now and row.address_hash == address_hash(address):
        owner = _decode(row)
        return OwnerLookupResult(CACHED_FOUND if owner else CACHED_NOT_FOUND, owner)

    if not source_budget.try_consume(SOURCE_ID, settings.rentcast_monthly_request_cap, now):
        return OwnerLookupResult(BUDGET_EXHAUSTED)

    own_client = client is None
    http = client or httpx.Client(timeout=20.0)
    try:
        res = http.get(
            settings.rentcast_properties_url,
            params={"address": address},
            headers={"X-Api-Key": settings.rentcast_api_key, "Accept": "application/json"},
        )
        if res.status_code == 404:  # RentCast has no record for this address (not billed)
            _store(db, external_id, address, None, now)
            return OwnerLookupResult(NOT_FOUND)
        res.raise_for_status()
        body = res.json()
        records = body if isinstance(body, list) else [body]
        record = next((r for r in records if isinstance(r, dict) and _same_place(address, r)), None)
        owner = _parse_owner(record) if record else None
        if owner is not None:
            owner = OwnerDetails(owner.names, owner.owner_type, owner.mailing_address, owner.owner_occupied, now.isoformat())
        _store(db, external_id, address, owner, now)
        return OwnerLookupResult(FOUND if owner else NOT_FOUND, owner)
    except Exception as exc:  # noqa: BLE001 - a failed lookup must never break the caller; nothing personal is logged
        db.rollback()
        logger.warning("owner lookup failed for %s: %s", SOURCE_ID, type(exc).__name__)
        return OwnerLookupResult(ERROR, reasons=(type(exc).__name__,))
    finally:
        if own_client:
            http.close()
