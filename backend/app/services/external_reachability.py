"""Show only the external rooms we can actually reach someone about (website only).

A room is **reachable** when the advertiser gave an email, or the property records name an owner with a mailing
address. A customer's interest in any other room could never be answered, so such rooms are left out of the website
results rather than shown and then wasted.

This runs LAST, after the licence, room-level and freshness rules, so a request is only ever spent on a room that would
otherwise be shown. Owners are found with one property-records request per zip code (up to 500 properties), matched to
the rooms by exact address; each answer is kept for 30 days, so a zip code already checked costs nothing again.

Safe by construction:

* it only removes cards, and the removed card takes its private record with it, exactly like the other gate rules;
* it does nothing unless owner lookup is switched on and configured (otherwise nothing could ever become reachable);
* a room absent from a zip's answer (which holds at most 500 properties) is "unknown", not "no owner": it is hidden
  and nothing is stored about it. The zip itself counts as checked for 30 days, so it is not requested again meanwhile;
* the number of requests per search and the monthly allowance are both capped, and a failed request changes nothing.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services import external_owner_lookup as owners
from app.services.external_candidate_gate import GateResult
from app.services.external_providers import ExternalCandidate

NOT_REACHABLE = "NOT_REACHABLE"
_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def active() -> bool:
    """The rule applies only while owner lookup is on and has a key, because otherwise no room could be reached
    through an owner and the website would show nothing."""
    return bool(settings.external_require_reachable and settings.rentcast_owner_lookup_enabled and settings.rentcast_api_key)


def _checks(private: Any) -> bool:
    return isinstance(private, ExternalCandidate) and private.source_id == owners.SOURCE_ID


def _advertiser_email(cand: ExternalCandidate) -> bool:
    return bool(cand.provider_contact and _EMAIL.match(cand.provider_contact.strip()))


def _owner_reachable(db: Session, cand: ExternalCandidate, now: datetime) -> bool:
    owner = owners.load_owner(db, owners.room_key(cand.dedupe_hash), now=now)
    return bool(owner and owner.names and owner.mailing_address)


def is_reachable(db: Session, cand: ExternalCandidate, now: datetime) -> bool:
    return _advertiser_email(cand) or _owner_reachable(db, cand, now)


def _record_owner(db: Session, cand: ExternalCandidate, record: dict[str, Any], now: datetime) -> None:
    """Keep what the property record says about this room: the owner if there is one, otherwise that there is none."""
    owners._store(db, owners.room_key(cand.dedupe_hash), cand.exact_address or "", owners._parse_owner(record), now)


def apply_reachability(
    db: Session, gate: GateResult, *, now: datetime | None = None, client: httpx.Client | None = None
) -> GateResult:
    """``gate`` with the unreachable rooms removed. Cards, private records and freshness labels stay paired."""
    if not active():
        return gate
    now = now or datetime.now(timezone.utc)

    # Rooms whose reachability is not yet known, grouped by zip code, in the order they would be shown.
    unknown: dict[str, list[ExternalCandidate]] = {}
    for private in gate.privates:
        if _checks(private) and not is_reachable(db, private, now):
            zip_code = owners.zip_of(private.exact_address)
            if zip_code and not owners.zip_checked(db, zip_code, now):
                unknown.setdefault(zip_code, []).append(private)

    requests_left = max(settings.external_owner_precheck_max_requests, 0)
    for zip_code, group in unknown.items():
        if requests_left <= 0:
            break
        requests_left -= 1
        records = owners.fetch_zip(db, zip_code, client=client, now=now)
        if records is None:
            continue  # nothing was asked, or it failed: leave these unchecked so a later search can try again
        for cand in group:
            record = owners.match_record(records, cand.exact_address or "", cand.external_id)
            if record is not None:
                _record_owner(db, cand, record, now)
        owners.mark_zip_checked(db, zip_code, now)

    kept = GateResult(dropped=list(gate.dropped))
    for i, private in enumerate(gate.privates):
        card = gate.cards[i]
        if _checks(private) and not is_reachable(db, private, now):
            kept.dropped.append((str(getattr(card, "source_id", "") or ""), NOT_REACHABLE))
            continue
        kept.cards.append(card)
        kept.privates.append(private)
        kept.freshness.append(gate.freshness[i])
    return kept
