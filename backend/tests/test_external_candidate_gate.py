"""Website gate on external candidates: licence, room-level and freshness
(ZR-EXT-API-001 SR-04, SR-06, SR-10, SR-19, SR-20, SR-21)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.models.external_search import ExternalOpportunity
from app.models.feature_flag import FeatureFlag
from app.services.external_candidate_gate import filter_external, room_still_available, source_may_release
from app.services.external_providers import ExternalCandidate
from app.services.source_rights_registry import registry

URL = "/api/public/rooms/search"
NOW = datetime.now(timezone.utc)


def _rule(sid="pf1", **kw):
    base = {"source_id": sid, "tier": "A", "allow_fallback": True, "masking_permitted": True, "is_active": True,
            "acquisition_mode": "PARTNER_FEED", "territories": ["GB"], "permitted_fields": ["approx_location"],
            "cache_ttl_seconds": 86400, "allow_direct_contact": True}
    base.update(kw)
    return base


def _card(sid="pf1"):
    return SimpleNamespace(source_id=sid)


def _opp(**kw):
    base = dict(external_opportunity_id="o-1", source_id="pf1", status="EXTERNAL_DISCOVERED", market_code="GB",
                approx_location="Leeds", room_type="Double room", verification_status="NOT_VERIFIED_BY_ZOIKO_ROOMS",
                discovered_at=NOW, source_last_seen_at=NOW)
    base.update(kw)
    return ExternalOpportunity(**base)


@pytest.fixture(autouse=True)
def _reset():
    registry._cache = None
    yield
    registry._cache = None


def _run(rule, private, sid="pf1"):
    registry._cache = {sid: rule}
    return filter_external([_card(sid)], [private], now=NOW)


def test_room_level_current_candidate_passes():
    out = _run(_rule(), _opp())
    assert len(out.cards) == 1 and out.dropped == []


def test_whole_property_is_not_a_room():                         # SR-04
    out = _run(_rule(), _opp(room_type="Apartment"))
    assert out.cards == [] and out.dropped == [("pf1", "NOT_ROOM_LEVEL:WHOLE_UNIT")]
    api = ExternalCandidate(source_id="pf1", external_id="1", room_type="Single Family", bedrooms=3)
    assert _run(_rule(), api).dropped == [("pf1", "NOT_ROOM_LEVEL:WHOLE_UNIT")]
    unknown = ExternalCandidate(source_id="pf1", external_id="2", room_type=None, bedrooms=3)
    assert _run(_rule(), unknown).dropped == [("pf1", "NOT_ROOM_LEVEL:UNKNOWN")]


def test_room_scope_rule_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(settings, "external_website_room_scope_only", False)
    assert len(_run(_rule(), _opp(room_type="Apartment")).cards) == 1


def test_a_stored_scope_beats_the_label():
    assert len(_run(_rule(), _opp(room_type="Apartment", inventory_scope="ROOM")).cards) == 1
    assert _run(_rule(), _opp(room_type="Double room", inventory_scope="WHOLE_UNIT")).cards == []


def test_licence_problems_drop_the_card():                       # SR-06
    out = _run(_rule(licence_expires_at=NOW - timedelta(days=1)), _opp())
    assert out.dropped == [("pf1", "LICENCE_EXPIRED")]
    assert _run(_rule(kill_switch=True), _opp()).dropped == [("pf1", "KILL_SWITCH")]
    assert _run(_rule(allow_query=False), _opp()).dropped == [("pf1", "QUERY_NOT_ALLOWED")]


def test_upload_only_contract_less_and_backlink_sources_never_show():   # SR-19/20/21
    assert _run(_rule("rightmove"), _opp(source_id="rightmove"), sid="rightmove").dropped[0][1] == "UNSUPPORTED_ADAPTER_KIND"
    assert _run(_rule("trademe_nz"), _opp(source_id="trademe_nz"), sid="trademe_nz").dropped[0][1] == "CONTRACT_REQUIRED"
    assert _run(_rule(backlink_requirement="link back"), _opp()).dropped == [("pf1", "BACKLINK_INCOMPATIBLE")]


def test_stale_inactive_or_unavailable_listing_is_suppressed():  # SR-10
    old = NOW - timedelta(days=10)
    assert _run(_rule(), _opp(source_last_seen_at=old, discovered_at=old)).dropped == [("pf1", "LISTING_STALE")]
    assert _run(_rule(max_acceptable_age_seconds=600), _opp(source_last_seen_at=NOW - timedelta(hours=1))).dropped == [("pf1", "LISTING_STALE")]
    assert _run(_rule(), _opp(listing_status="INACTIVE")).dropped == [("pf1", "LISTING_UNAVAILABLE")]
    assert _run(_rule(), _opp(room_availability="UNAVAILABLE")).dropped == [("pf1", "LISTING_UNAVAILABLE")]


def test_unknown_source_and_placeholder_cards():
    registry._cache = {}
    assert filter_external([_card("ghost")], [None], now=NOW).dropped == [("ghost", "SOURCE_NOT_ACTIVE")]
    registry._cache = {"demo": _rule("demo")}
    assert len(filter_external([_card("demo")], [None], now=NOW).cards) == 1   # no source record to judge


def test_dropping_keeps_cards_and_privates_aligned():
    registry._cache = {"pf1": _rule()}
    keep, drop = _opp(external_opportunity_id="k"), _opp(external_opportunity_id="d", room_type="Apartment")
    out = filter_external([_card(), _card(), _card()], [drop, keep, None], now=NOW)
    assert out.privates == [keep, None] and len(out.cards) == 2


def test_release_time_checks():
    registry._cache = {"pf1": _rule()}
    assert room_still_available(_opp(), NOW)
    assert not room_still_available(_opp(listing_status="INACTIVE"), NOW)
    old = NOW - timedelta(days=9)
    assert not room_still_available(_opp(source_last_seen_at=old, discovered_at=old), NOW)
    assert source_may_release("pf1", NOW)
    registry._cache = {"pf1": _rule(licence_expires_at=NOW - timedelta(days=1))}
    assert not source_may_release("pf1", NOW)                     # SR-06
    registry._cache = {"pf1": _rule(kill_switch=True)}
    assert not source_may_release("pf1", NOW)
    registry._cache = {}
    assert not source_may_release("pf1", NOW)


# --- through the real website route ------------------------------------------------


def _public_flag(db):
    db.add(FeatureFlag(name="external.public_search_fallback", value=True, note="t", enabled_by="t"))
    db.flush()


def test_route_shows_room_and_hides_whole_property(client, db_session, external_activated, monkeypatch):
    monkeypatch.setattr(settings, "public_room_search_rate_limit_max", 1000)
    _public_flag(db_session)
    registry._cache = {"pf1": _rule(permitted_fields=["approx_location", "room_type"])}
    db_session.add_all([_opp(external_opportunity_id="room", room_type="Double room", dedupe_hash="h1"),
                        _opp(external_opportunity_id="flat", room_type="Apartment", dedupe_hash="h2")])
    db_session.flush()
    body = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()
    assert body["state"] == "EXTERNAL_DISCOVERED"
    assert len(body["external_matches"]) == 1 and len(body["external_handles"]) == 1
    assert body["external_matches"][0]["room_type"] == "Double room"


def test_route_falls_back_to_zero_when_every_card_is_filtered(client, db_session, external_activated, monkeypatch):
    monkeypatch.setattr(settings, "public_room_search_rate_limit_max", 1000)
    _public_flag(db_session)
    registry._cache = {"pf1": _rule(licence_expires_at=NOW - timedelta(days=1))}
    db_session.add(_opp(dedupe_hash="h3"))
    db_session.flush()
    body = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()
    # an expired licence means the source is never queried for display, same as no source
    assert body["external_matches"] == [] and body["external_handles"] == []
    assert body["state"] in ("INTERNAL_ZERO", "BLOCKED")


# -- only recent listings: an old advert has probably been taken -------------------------------------------

def _room(i, days, fetched_days_ago=None, **kw):
    fetched = (NOW - timedelta(days=fetched_days_ago)).isoformat() if fetched_days_ago is not None else None
    base = dict(source_id="pf1", external_id=f"r{i}", room_type="Double room", bedrooms=1, days_on_market=days, fetched_at=fetched)
    base.update(kw)
    return ExternalCandidate(**base)


def _many(privates, rule=None):
    registry._cache = {"pf1": rule or _rule(acquisition_mode="LICENSED_API")}
    return filter_external([_card("pf1") for _ in privates], privates, now=NOW)


def test_a_room_listed_longer_than_the_limit_is_not_shown(monkeypatch):
    monkeypatch.setattr(settings, "external_max_days_on_market", 30)
    out = _many([_room(1, 29), _room(2, 30), _room(3, 31), _room(4, 90)])
    assert [p.external_id for p in out.privates] == ["r1", "r2"]  # 30 days is still allowed, 31 is not
    assert out.dropped == [("pf1", "LISTING_OLD:31"), ("pf1", "LISTING_OLD:90")]


def test_a_room_with_no_stated_age_is_kept_because_nothing_says_it_is_old(monkeypatch):
    monkeypatch.setattr(settings, "external_max_days_on_market", 30)
    out = _many([_room(1, None), _room(2, 5)])
    assert sorted(p.external_id for p in out.privates) == ["r1", "r2"] and out.dropped == []


def test_days_since_we_fetched_it_count_so_a_stored_room_does_not_look_younger(monkeypatch):
    monkeypatch.setattr(settings, "external_max_days_on_market", 30)
    out = _many([_room(1, 25, fetched_days_ago=2), _room(2, 25, fetched_days_ago=9)])
    assert [p.external_id for p in out.privates] == ["r1"]  # 25 + 2 = 27 is fine; 25 + 9 = 34 is not
    assert out.dropped == [("pf1", "LISTING_OLD:34")]


def test_the_limit_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(settings, "external_max_days_on_market", 0)
    assert len(_many([_room(1, 400), _room(2, 3)]).cards) == 2


def test_the_newest_rooms_come_first_and_everything_stays_paired(monkeypatch):
    monkeypatch.setattr(settings, "external_max_days_on_market", 60)
    privates = [_room(1, 40), _room(2, 3), _room(3, None), _room(4, 12), _room(5, 3)]
    cards = [SimpleNamespace(source_id="pf1", tag=p.external_id) for p in privates]
    registry._cache = {"pf1": _rule(acquisition_mode="LICENSED_API")}
    out = filter_external(cards, privates, now=NOW)
    assert [p.external_id for p in out.privates] == ["r2", "r5", "r4", "r1", "r3"]  # newest first, unknown age last
    assert [c.tag for c in out.cards] == [p.external_id for p in out.privates]  # each card still has its own record
    assert len(out.freshness) == len(out.cards)


def test_each_source_keeps_its_own_place_in_the_order(monkeypatch):
    monkeypatch.setattr(settings, "external_max_days_on_market", 60)
    registry._cache = {"a": _rule("a", acquisition_mode="LICENSED_API"), "b": _rule("b", acquisition_mode="LICENSED_API")}
    privates = [_room(1, 20, source_id="a"), _room(2, 2, source_id="a"), _room(3, 1, source_id="b")]
    out = filter_external([_card(p.source_id) for p in privates], privates, now=NOW)
    assert [p.external_id for p in out.privates] == ["r2", "r1", "r3"]  # source a first (newest within it), then b


def test_a_partner_feed_listing_is_not_judged_by_days_on_market(monkeypatch):
    monkeypatch.setattr(settings, "external_max_days_on_market", 1)
    assert len(_run(_rule(), _opp()).cards) == 1  # it has its own staleness rule (SR-10)
