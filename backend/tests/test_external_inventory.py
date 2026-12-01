"""Room taxonomy, readiness and duplicate keys (ZR-EXT-API-001 SS7, SR-04, SR-05, SR-11)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services import external_inventory as inv

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("room_type,bedrooms,expected", [
    ("Single Room", None, inv.ROOM),
    ("Double room in shared house", 3, inv.ROOM),
    ("En-suite room to let", None, inv.ROOM),
    ("PRIVATE_ROOM", None, inv.ROOM),
    ("SINGLE_FAMILY", 3, inv.WHOLE_UNIT),
    ("Bed space", None, inv.BED_SPACE),
    ("Shared room", None, inv.SHARED_ROOM),
    ("Apartment", 3, inv.WHOLE_UNIT),          # SR-04: 3 bedrooms is NOT 3 rooms
    ("Single Family", 4, inv.WHOLE_UNIT),
    ("1BHK", None, inv.WHOLE_UNIT),
    ("3 bedroom flat", 3, inv.WHOLE_UNIT),
    ("Living room flat", None, inv.WHOLE_UNIT),
    (None, 4, inv.UNKNOWN),                    # bedrooms alone never makes a room
    ("", None, inv.UNKNOWN),
    ("Mystery", None, inv.UNKNOWN),
])
def test_classify_scope(room_type, bedrooms, expected):
    assert inv.classify_scope(room_type, bedrooms) == expected


def test_room_assertion_trusted_only_from_a_room_level_source():
    assert inv.classify_scope("Apartment", asserted="ROOM", source_has_room_records=True) == inv.ROOM
    # same claim from a source not registered for rooms is ignored: it stays a whole unit
    assert inv.classify_scope("Apartment", asserted="ROOM", source_has_room_records=False) == inv.WHOLE_UNIT
    # saying "whole unit" is always believed
    assert inv.classify_scope("Room", asserted="WHOLE_UNIT") == inv.WHOLE_UNIT


def test_currency_window_and_unknown_timestamp():
    assert inv.is_current(NOW - timedelta(hours=1), 3600 * 2, NOW)
    assert not inv.is_current(NOW - timedelta(hours=3), 3600 * 2, NOW)
    assert not inv.is_current(None, 3600, NOW)                       # unknown is not current
    assert not inv.is_current(NOW - timedelta(days=8), None, NOW)    # default window is a week
    assert inv.is_current(NOW - timedelta(days=6), None, NOW)
    naive = (NOW - timedelta(minutes=5)).replace(tzinfo=None)
    assert inv.is_current(naive, 3600, NOW)                          # naive DB timestamps are read as UTC


def test_real_time_label_needs_an_event_feed_and_recent_contact():
    recent = NOW - timedelta(minutes=5)
    assert inv.may_label_real_time(has_event_feed=True, last_seen_at=recent, now=NOW)
    assert not inv.may_label_real_time(has_event_feed=False, last_seen_at=recent, now=NOW)   # polled/daily feed
    assert not inv.may_label_real_time(has_event_feed=True, last_seen_at=NOW - timedelta(hours=1), now=NOW)
    assert inv.freshness_label(has_event_feed=False, last_seen_at=recent, now=NOW).startswith("Last checked")
    assert inv.freshness_label(has_event_feed=True, last_seen_at=recent, now=NOW) == "Live"


def _ready(**kw):
    args = dict(rule={"licence_id": "L1", "live_verified_at": NOW, "max_acceptable_age_seconds": 3600},
                listing_status="ACTIVE", last_seen_at=NOW - timedelta(minutes=1), room_availability="UNCONFIRMED",
                scope=inv.ROOM, contact_present=True, outreach_route_approved=True, now=NOW)
    args.update(kw)
    return inv.readiness(**args)


def test_readiness_levels_and_bookable_is_never_reached():
    assert _ready() == [inv.LIVE_API_ACCESS, inv.CURRENT_LISTING, inv.PROVIDER_CONTACT_AVAILABLE]
    assert inv.ROOM_CONFIRMED_AVAILABLE in _ready(room_availability="VERIFIED_AVAILABLE")
    assert inv.BOOKABLE not in _ready(room_availability="VERIFIED_AVAILABLE")
    # a whole property can never be "room confirmed available"
    assert inv.ROOM_CONFIRMED_AVAILABLE not in _ready(room_availability="VERIFIED_AVAILABLE", scope=inv.WHOLE_UNIT)


def test_live_access_needs_evidence_not_just_a_key():
    assert inv.LIVE_API_ACCESS not in _ready(rule={"max_acceptable_age_seconds": 3600})
    assert inv.LIVE_API_ACCESS not in _ready(rule={"licence_id": "L1"})            # no real response seen yet
    assert inv.PROVIDER_CONTACT_AVAILABLE not in _ready(outreach_route_approved=False)
    assert inv.PROVIDER_CONTACT_AVAILABLE not in _ready(contact_present=False)      # SR-09: no invented contact


def test_canonical_key_matches_the_same_listing_across_feeds_and_separates_rooms():
    a = inv.canonical_key("12 High Street, Leeds", scope=inv.ROOM, price_minor=45000, room_type="Double room")
    b = inv.canonical_key("12  HIGH ST  Leeds", scope=inv.ROOM, price_minor=45000, room_type="double room")
    assert a == b
    other_room = inv.canonical_key("12 High Street, Leeds", scope=inv.ROOM, price_minor=52000, room_type="Double room")
    assert a != other_room                                   # another room in the same house
    assert inv.canonical_key(None, scope=inv.ROOM, price_minor=1) is None   # no address, nothing merged on a guess
