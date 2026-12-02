"""Database cache of rooms fetched from source APIs: stored once, reused, expired, never raising."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.external_search import ExternalListingCache
from app.services import external_listing_store as store
from app.services import external_providers
from app.services.external_providers import ExternalCandidate

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def _room(i: int = 1, **kw) -> ExternalCandidate:
    base = dict(
        source_id="fake", external_id=f"r{i}", city="Dallas", region="TX", country="US", room_type="Apartment",
        bedrooms=2, advertised_price_minor=165000, currency="USD", price_period="MONTH",
        exact_address="1 Private Rd, Dallas", provider_name="Dana Agent", provider_contact="agent@example.com",
        bathrooms=1.0, square_feet=950, image_urls=("https://img.test/a.jpg",),
    )
    base.update(kw)
    return ExternalCandidate(**base)


@pytest.fixture(autouse=True)
def _ten_days(monkeypatch):
    monkeypatch.setattr(settings, "external_listing_cache_days", 10)
    external_providers.clear_cache()
    yield
    external_providers.clear_cache()


def test_round_trip_keeps_every_field_and_says_when_it_was_fetched(db_session):
    store.save(db_session, "fake", "Dallas", [_room(1), _room(2)], now=NOW)
    rooms = store.load(db_session, "fake", " dallas ", 10, now=NOW + timedelta(days=3))
    assert [r.external_id for r in rooms] == ["r1", "r2"] or sorted(r.external_id for r in rooms) == ["r1", "r2"]
    first = next(r for r in rooms if r.external_id == "r1")
    assert first.provider_contact == "agent@example.com" and first.exact_address == "1 Private Rd, Dallas"
    assert first.image_urls == ("https://img.test/a.jpg",) and first.square_feet == 950
    assert first.fetched_at == NOW.isoformat()


def test_owner_and_address_are_encrypted_at_rest(db_session):
    store.save(db_session, "fake", "Dallas", [_room()], now=NOW)
    stored = " ".join(str(r.payload_encrypted) for r in db_session.scalars(select(ExternalListingCache)))
    assert "agent@example.com" not in stored and "Private Rd" not in stored


def test_expires_after_the_configured_days_and_is_purged(db_session):
    store.save(db_session, "fake", "Dallas", [_room()], now=NOW)
    assert store.load(db_session, "fake", "Dallas", 10, now=NOW + timedelta(days=9, hours=23)) is not None
    assert store.load(db_session, "fake", "Dallas", 10, now=NOW + timedelta(days=10, minutes=1)) is None
    store.save(db_session, "fake", "Austin", [_room(9, city="Austin")], now=NOW + timedelta(days=11))
    cities = {r.city_key for r in db_session.scalars(select(ExternalListingCache))}
    assert cities == {"austin"}  # the expired Dallas rows were purged


def test_an_empty_answer_is_remembered_too(db_session):
    assert store.load(db_session, "fake", "Nowhere", 10, now=NOW) is None  # never fetched
    store.save(db_session, "fake", "Nowhere", [], now=NOW)
    assert store.load(db_session, "fake", "Nowhere", 10, now=NOW) == []  # fetched, nothing there


def test_saving_again_replaces_the_old_rooms(db_session):
    store.save(db_session, "fake", "Dallas", [_room(1), _room(2)], now=NOW)
    store.save(db_session, "fake", "Dallas", [_room(3)], now=NOW + timedelta(days=1))
    assert [r.external_id for r in store.load(db_session, "fake", "Dallas", 10, now=NOW + timedelta(days=1))] == ["r3"]


class _Provider:
    source_id = "fake"
    countries = frozenset({"US"})
    calls = 0

    def search(self, client, *, city, limit):
        type(self).calls += 1
        return [_room(1)]


def _use_db(monkeypatch, db_session):
    @contextmanager
    def scope():
        yield db_session

    monkeypatch.setattr(store, "session_scope", scope)


def test_a_second_search_reuses_the_stored_rooms_without_calling_the_source(db_session, monkeypatch):
    _Provider.calls = 0
    _use_db(monkeypatch, db_session)
    first = external_providers.fetch_candidates(_Provider(), city="Dallas", limit=5, ttl_seconds=0)
    external_providers.clear_cache()  # as after a restart: no memory copy
    second = external_providers.fetch_candidates(_Provider(), city="dallas", limit=5, ttl_seconds=0)
    assert _Provider.calls == 1
    assert first[0].fetched_at is not None and second[0].fetched_at == first[0].fetched_at
    assert second[0].external_id == "r1"


def test_a_broken_cache_never_breaks_the_search(db_session, monkeypatch):
    _Provider.calls = 0

    @contextmanager
    def broken():
        raise RuntimeError("database down")
        yield  # pragma: no cover

    monkeypatch.setattr(store, "session_scope", broken)
    rooms = external_providers.fetch_candidates(_Provider(), city="Dallas", limit=5, ttl_seconds=0)
    assert [r.external_id for r in rooms] == ["r1"] and _Provider.calls == 1


def test_switched_off_with_zero_days(db_session, monkeypatch):
    monkeypatch.setattr(settings, "external_listing_cache_days", 0)
    assert store.reuse("fake", "Dallas", 5) is None
    store.remember("fake", "Dallas", [_room()])  # must not touch any database


def test_a_reused_room_says_when_it_was_really_checked_not_now():
    from app.services.external_candidate_gate import _freshness

    checked = datetime(2026, 11, 24, 9, 30, tzinfo=timezone.utc)
    reused = _room(fetched_at=checked.isoformat())
    assert _freshness(reused, {}, NOW) == "Last checked 24 Nov 2026 09:30 UTC"
    assert _freshness(_room(), {}, NOW) == "Last checked 27 Nov 2026 12:00 UTC"  # a live call for this search


def test_website_room_details_say_what_kind_of_inventory_it_is_and_hide_the_owner():
    from app.api.routes.public_room_search import _room_details

    details = _room_details(_room())
    assert details["inventory_scope"] == "WHOLE_UNIT"
    assert details["bedrooms"] == 2 and details["square_feet"] == 950
    leaked = str(details).lower()
    assert "agent@example.com" not in leaked and "private rd" not in leaked and "dana" not in leaked


def test_a_hash_reference_never_trips_the_contact_data_check_in_the_event_log():
    import re

    from app.api.routes.public_room_search import _hash_ref
    from app.services.external_events import _PII

    for digits_heavy in ("1234567890123456", "0000000000000000", "123456789abcdef0", "abcdef0123456789"):
        ref = _hash_ref(digits_heavy)
        assert not _PII.search(f"snapshot=1;filter={ref};channel=website"), ref
    assert re.fullmatch(r"[0-9a-f]{8}x[0-9a-f]{8}", _hash_ref("0123456789abcdef"))


def test_a_repeat_view_from_memory_keeps_the_real_fetch_time(monkeypatch):
    """Not 'now': the memory copy carries the moment the source was really asked."""
    _Provider.calls = 0
    monkeypatch.setattr(settings, "external_listing_cache_days", 0)
    a = external_providers.fetch_candidates(_Provider(), city="Dallas", limit=5, ttl_seconds=3600)
    b = external_providers.fetch_candidates(_Provider(), city="Dallas", limit=5, ttl_seconds=3600)
    assert _Provider.calls == 1 and a[0].fetched_at and b[0].fetched_at == a[0].fetched_at
