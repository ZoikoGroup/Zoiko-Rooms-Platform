"""Website-only gate on external candidates (ZR-EXT-API-001 SS2, SS7, SR-04/06/10/19-21).

The shared orchestrator finds candidates; this runs afterwards, on the website route
only, and removes any card the spec says must not be shown. It never adds anything and
never changes the assistant:

* the source's licence is expired, not yet effective, killed, or lacks a right (SR-06);
* the source is an upload-only interface or needs a written exception it lacks (SR-19/20);
* the source needs a back-link a masked card cannot give (SR-21);
* the candidate is a whole property, not a room (SR-04);
* the listing is inactive, marked unavailable, or older than the agreed window (SR-10).

A dropped card takes its private record with it, so no sealed handle is ever made for it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

from app.core.config import settings
from app.models.external_search import ExternalOpportunity
from app.services.external_inventory import (
    classify_scope, effective_availability, freshness_label, is_current, is_room_level,
)
from app.services.provider_certification import certifications
from app.services.source_licence import DISPLAY, QUERY, evaluate_use
from app.services.source_rights_registry import registry


@dataclass
class GateResult:
    cards: list[Any] = field(default_factory=list)
    privates: list[Any] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)  # (source_id, reason code)
    freshness: list[str] = field(default_factory=list)  # one label per kept card, e.g. "Last checked ..."


def _scope_of(private: Any) -> str | None:
    if isinstance(private, ExternalOpportunity):
        return private.inventory_scope or classify_scope(private.room_type)
    if private is None:
        return None  # a placeholder card carries no source record to judge
    return classify_scope(getattr(private, "room_type", None), getattr(private, "bedrooms", None))


def days_listed(private: Any, now: datetime) -> int | None:
    """How many days a source room has been advertised as of ``now``, or None when the source did not say.

    The source reports "days on market" at the moment we asked it. A room reused from the database cache was asked
    some days ago, so those days are added: a room first fetched at 25 days and reused 10 days later is 35 days old."""
    if isinstance(private, ExternalOpportunity) or private is None:
        return None
    days = getattr(private, "days_on_market", None)
    if isinstance(days, bool) or not isinstance(days, (int, float)) or days < 0:
        return None
    since = 0
    fetched = getattr(private, "fetched_at", None)
    if fetched:
        try:
            since = max((now - datetime.fromisoformat(fetched)).days, 0)
        except (ValueError, TypeError):
            since = 0
    return int(days) + since


def _reason(card: Any, private: Any, rule: dict[str, Any] | None, now: datetime) -> str | None:
    blockers = evaluate_use(rule, purpose=QUERY, now=now) or evaluate_use(rule, purpose=DISPLAY, now=now)
    if blockers:
        return blockers[0]
    # ZR-EXT-DQ-001 SS1.2 P0: RentCast records are whole-property adverts, never verified rooms. Hidden
    # from the public site until the kill switch is turned on.
    if str(getattr(card, "source_id", "") or "") == "rentcast" and not settings.rentcast_public_external_cards_enabled:
        return "PUBLIC_CARDS_DISABLED"
    # ZR-EXT-GATE-003 G00: with certification enforced, a source is shown only while an enabling certification
    # for its exact market and capabilities exists. Unknown, expired, suspended or off-market means no card.
    if settings.external_require_certification:
        source_id = str(getattr(card, "source_id", "") or "")
        markets = list((rule or {}).get("territories") or []) or [str(getattr(private, "market_code", "") or "")]
        blockers = certifications.blockers(source_id, markets, now=now)
        if blockers:
            return f"NOT_CERTIFIED:{blockers[0]}"
    if private is None:
        return None
    # A lead taken down (reported, withdrawn by its source, or blocked) is never shown (ZR-EXT-DQ-001 SS10.1 SUPPRESSED).
    if isinstance(private, ExternalOpportunity) and private.status == "BLOCKED":
        return "SUPPRESSED"
    if settings.external_website_room_scope_only:
        scope = _scope_of(private)
        if not is_room_level(scope):
            return f"NOT_ROOM_LEVEL:{scope}"
    limit = settings.external_max_days_on_market
    age = days_listed(private, now)
    if limit > 0 and age is not None and age > limit:
        return f"LISTING_OLD:{age}"  # advertised too long ago: it has probably been taken
    if isinstance(private, ExternalOpportunity):
        if private.listing_status == "INACTIVE" or private.room_availability == "UNAVAILABLE":
            return "LISTING_UNAVAILABLE"
        seen = private.source_last_seen_at or private.discovered_at
        if not is_current(seen, (rule or {}).get("max_acceptable_age_seconds"), now):
            return "LISTING_STALE"
    return None


def filter_external(
    cards: Sequence[Any], privates: Sequence[Any], *, now: datetime | None = None
) -> GateResult:
    now = now or datetime.now(timezone.utc)
    out = GateResult()
    for i, card in enumerate(cards):
        private = privates[i] if i < len(privates) else None
        source_id = str(getattr(card, "source_id", "") or "")
        reason = _reason(card, private, registry.get(source_id), now)
        if reason:
            out.dropped.append((source_id, reason))
            continue
        out.cards.append(card)
        out.privates.append(private)
        out.freshness.append(_freshness(private, registry.get(source_id), now))
    _newest_first(out, now)
    return out


def _newest_first(out: GateResult, now: datetime) -> None:
    """Within each source, the most recently listed rooms first (a room with no stated age goes after those with one).
    Sources keep the order the orchestrator gave them, so a contracted partner feed still comes before a licensed API.
    The cards, private records and freshness labels are reordered together, so they stay paired."""
    first_seen: dict[str, int] = {}
    for card in out.cards:
        first_seen.setdefault(str(getattr(card, "source_id", "") or ""), len(first_seen))

    def key(i: int) -> tuple[int, int, int]:
        age = days_listed(out.privates[i], now)
        return (first_seen[str(getattr(out.cards[i], "source_id", "") or "")], 0 if age is not None else 1, age or 0)

    order = sorted(range(len(out.cards)), key=key)  # sorted() is stable: equal ages keep the source's own order
    out.cards = [out.cards[i] for i in order]
    out.privates = [out.privates[i] for i in order]
    out.freshness = [out.freshness[i] for i in order]


def _freshness(private: Any, rule: dict[str, Any] | None, now: datetime) -> str:
    """What the card may say about how current it is. Only a source that pushes signed change
    events and was heard from in the last 15 minutes may say "Live"; everything else says when
    it was last checked (ZR-EXT-API-001 SS7.3: a polled or daily feed is never "real-time")."""
    if isinstance(private, ExternalOpportunity):
        seen = private.source_last_seen_at or private.discovered_at
    else:
        # A room reused from the database cache says when its source was really asked; otherwise it came
        # from a live API call made for this very search.
        fetched = getattr(private, "fetched_at", None)
        seen = datetime.fromisoformat(fetched) if fetched else now
    return freshness_label(has_event_feed=bool((rule or {}).get("webhook_secret_env")), last_seen_at=seen, now=now)


def room_still_available(opp: ExternalOpportunity, now: datetime | None = None) -> bool:
    """Release-time check: the source has not withdrawn the room and our copy is not stale."""
    now = now or datetime.now(timezone.utc)
    if opp.listing_status == "INACTIVE" or opp.room_availability == "UNAVAILABLE":
        return False
    # ZR-EXT-DQ-001 SS8.1: a provider's "available" confirmation is rechecked at the moment of introduction;
    # one older than the TTL no longer counts, so the case waits for a fresh confirmation.
    if (
        opp.room_availability == "VERIFIED_AVAILABLE"
        and effective_availability(
            opp.room_availability, opp.availability_confirmed_at,
            settings.external_availability_confirmation_ttl_seconds, now,
        ) == "EXPIRED"
    ):
        return False
    rule = registry.get(opp.source_id) or {}
    return is_current(opp.source_last_seen_at or opp.discovered_at, rule.get("max_acceptable_age_seconds"), now)


def source_may_release(source_id: str, now: datetime | None = None) -> bool:
    """Release-time licence check: an expired licence, a kill switch or a withdrawn query
    right stops an introduction (SR-06). Whether the provider could be CONTACTED is decided
    earlier, at outreach (SR-07); release only discloses the renter's own, consented data."""
    rule = registry.get(source_id)
    return bool(rule) and not evaluate_use(rule, purpose=QUERY, now=now)
