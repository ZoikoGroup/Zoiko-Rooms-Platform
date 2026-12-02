"""ZR-EXT-DQ-001 (Document 01) controls: RentCast kill switch, fee-sharing switch, precautionary
suppression on a report, provider-confirmation expiry and the orthogonal trust state."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.models.external_search import ExternalOpportunity
from app.services.external_candidate_gate import filter_external
from app.services.external_inventory import effective_availability
from app.services.external_trust_state import describe
from app.services.source_rights_registry import registry

NOW = datetime.now(timezone.utc)


def _rule(sid="rentcast", **kw):
    base = {"source_id": sid, "tier": "B", "allow_fallback": True, "masking_permitted": True, "is_active": True,
            "acquisition_mode": "LICENSED_API", "territories": ["US"], "permitted_fields": ["approx_location"],
            "cache_ttl_seconds": 86400, "allow_direct_contact": True}
    base.update(kw)
    return base


def _opp(**kw):
    base = dict(external_opportunity_id="ext_syn_0007", source_id="rentcast", status="EXTERNAL_DISCOVERED",
                market_code="US", approx_location="Dallas", room_type="Private room",
                verification_status="NOT_VERIFIED_BY_ZOIKO_ROOMS", discovered_at=NOW, source_last_seen_at=NOW,
                inventory_scope="ROOM", listing_status="ACTIVE", room_availability="UNCONFIRMED")
    base.update(kw)
    return ExternalOpportunity(**base)


@pytest.fixture(autouse=True)
def _reset():
    registry._cache = None
    yield
    registry._cache = None


def _gate(private, sid="rentcast", rule=None):
    registry._cache = {sid: rule or _rule(sid)}
    return filter_external([SimpleNamespace(source_id=sid)], [private], now=NOW)


# -- P0 kill switch --------------------------------------------------------------------------------

def test_rentcast_cards_hidden_by_default():
    assert settings.rentcast_public_external_cards_enabled is False
    out = _gate(_opp())
    assert out.cards == [] and out.dropped == [("rentcast", "PUBLIC_CARDS_DISABLED")]


def test_rentcast_cards_shown_only_when_switch_on(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)
    assert len(_gate(_opp()).cards) == 1


def test_kill_switch_does_not_touch_other_sources():
    out = _gate(_opp(source_id="pf1"), sid="pf1", rule=_rule("pf1", territories=["GB"]))
    assert len(out.cards) == 1


# -- precautionary suppression ----------------------------------------------------------------------

def test_blocked_lead_is_never_shown(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)
    out = _gate(_opp(status="BLOCKED"))
    assert out.cards == [] and out.dropped == [("rentcast", "SUPPRESSED")]


# -- provider confirmation expires ------------------------------------------------------------------

def test_confirmation_inside_ttl_holds():
    assert effective_availability("VERIFIED_AVAILABLE", NOW - timedelta(minutes=10), 1800, NOW) == "VERIFIED_AVAILABLE"


def test_confirmation_past_ttl_expires():
    assert effective_availability("VERIFIED_AVAILABLE", NOW - timedelta(minutes=31), 1800, NOW) == "EXPIRED"


def test_confirmation_without_a_time_fails_closed():
    assert effective_availability("VERIFIED_AVAILABLE", None, 1800, NOW) == "EXPIRED"


def test_recent_last_seen_never_upgrades_unconfirmed():
    assert effective_availability("UNCONFIRMED", NOW, 1800, NOW) == "UNCONFIRMED"
    assert effective_availability("UNAVAILABLE", NOW, 1800, NOW) == "UNAVAILABLE"


# -- trust state (SS10.3) ---------------------------------------------------------------------------

def test_rentcast_property_is_explicit_about_everything_unknown():
    d = describe(_opp(inventory_scope="WHOLE_UNIT"), _rule(), NOW)
    assert d["inventoryKind"] == "WHOLE_PROPERTY"
    assert d["sourceAdvertisedStatus"] == "ACTIVE"
    assert d["availability"] == "SOURCE_ADVERTISED"          # advertised, never available
    assert d["authorityEvidence"] == "UNKNOWN" and d["propertyEvidence"] == "UNREVIEWED"
    assert d["contactability"] == "MISSING"
    assert d["bookable"] is False and d["publicDisplayPermitted"] is False
    assert {"NO_ROOM_UNIT_EVIDENCE", "NO_PROVIDER_AUTHORITY", "PUBLIC_CARDS_DISABLED"} <= set(d["reasonCodes"])


def test_room_with_rights_is_public_unverified_never_verified(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)
    d = describe(_opp(), _rule(), NOW)
    assert d["displayState"] == "PUBLIC_UNVERIFIED" and d["publicDisplayPermitted"] is True
    assert d["bookable"] is False


def test_verified_partner_needs_property_and_authority(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)
    # A verified provider does not verify the property (ZR-EXT-DQ-001 SS4.1): property evidence is separate.
    assert describe(_opp(verification_status="VERIFIED_AUTHORITY"), _rule(), NOW)["displayState"] == "PUBLIC_UNVERIFIED"
    d = describe(_opp(verification_status="VERIFIED_AUTHORITY"), _rule(), NOW, location_state="CORROBORATED")
    assert d["displayState"] == "VERIFIED_PARTNER"
    assert d["availability"] == "SOURCE_ADVERTISED"          # authority never implies availability
    d2 = describe(_opp(verification_status="VERIFIED_IDENTITY"), _rule(), NOW)
    assert d2["displayState"] == "PUBLIC_UNVERIFIED"


def test_expired_confirmation_reads_as_not_confirmed(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)
    stale = _opp(room_availability="VERIFIED_AVAILABLE", availability_confirmed_at=NOW - timedelta(hours=2))
    d = describe(stale, _rule(), NOW)
    assert d["availability"] == "EXPIRED" and "AVAILABILITY_NOT_CONFIRMED" in d["reasonCodes"]
    fresh = _opp(room_availability="VERIFIED_AVAILABLE", availability_confirmed_at=NOW - timedelta(minutes=5))
    assert describe(fresh, _rule(), NOW)["availability"] == "PROVIDER_CONFIRMED"


def test_inactive_or_blocked_or_expired_licence_suppresses(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)
    assert describe(_opp(listing_status="INACTIVE"), _rule(), NOW)["displayState"] == "SUPPRESSED"
    assert describe(_opp(status="BLOCKED"), _rule(), NOW)["displayState"] == "SUPPRESSED"
    expired = _rule(licence_expires_at=NOW - timedelta(days=1))
    d = describe(_opp(), expired, NOW)
    assert d["rights"] == "EXPIRED" and d["displayState"] == "SUPPRESSED"


def test_no_registry_row_is_not_reviewed_and_internal_only(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)
    d = describe(_opp(), None, NOW)
    assert d["rights"] == "NOT_REVIEWED" and d["displayState"] == "INTERNAL_ONLY"


def test_describe_never_exposes_contact_or_address():
    d = describe(_opp(provider_contact_encrypted="x", exact_address_encrypted="y"), _rule(), NOW)
    assert d["contactability"] == "UNVALIDATED"
    assert "x" not in d.values() and "y" not in d.values()


# -- fee-sharing switch -----------------------------------------------------------------------------

def test_fee_sharing_switch_defaults_off():
    assert settings.external_partner_fee_sharing_enabled is False


def test_one_off_introduction_not_offered_while_switch_off(db_session):
    from app.services.provider_journey import one_off_intro_enabled

    assert one_off_intro_enabled(db_session, "GB") is False


def test_production_refuses_fee_sharing_switch():
    from cryptography.fernet import Fernet
    from pydantic import ValidationError

    from app.core.config import Settings

    base = dict(environment="production", jwt_secret="a" * 48, seed_admin_password="a-secure-password-123",
                cookie_secure=True, field_encryption_key=Fernet.generate_key().decode(), database_url="sqlite://")
    assert Settings(**base).external_partner_fee_sharing_enabled is False
    with pytest.raises(ValidationError) as exc:
        Settings(**base, external_partner_fee_sharing_enabled=True)
    assert "EXTERNAL_PARTNER_FEE_SHARING_ENABLED" in str(exc.value)


# -- release-time recheck (SS8.1) ------------------------------------------------------------------

def test_expired_confirmation_blocks_release(monkeypatch):
    from app.services.external_candidate_gate import room_still_available

    registry._cache = {"rentcast": _rule()}
    stale = _opp(room_availability="VERIFIED_AVAILABLE", availability_confirmed_at=NOW - timedelta(hours=1))
    fresh = _opp(room_availability="VERIFIED_AVAILABLE", availability_confirmed_at=NOW - timedelta(minutes=1))
    assert room_still_available(stale, NOW) is False
    assert room_still_available(fresh, NOW) is True
    assert room_still_available(_opp(room_availability="UNCONFIRMED"), NOW) is True   # unchanged behaviour


# -- test data is never production inventory (T40) -------------------------------------------------

def test_demo_source_and_manual_mode_are_test_datasets(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)
    d = describe(_opp(source_id="demo"), _rule("demo"), NOW)
    assert d["origin"] == "TEST_DATASET" and d["displayState"] == "INTERNAL_ONLY"
    monkeypatch.setattr(settings, "rentcast_manual_mode", True)
    d = describe(_opp(), _rule(), NOW)
    assert d["origin"] == "TEST_DATASET" and "TEST_DATASET" in d["reasonCodes"]


# -- location quality (T13) -----------------------------------------------------------------------

@pytest.mark.parametrize("addr,lat,lon,state", [
    (None, None, None, "NO_ADDRESS"),
    ("Dallas, TX", None, None, "AREA_ONLY"),
    ("100 Main St, Dallas, TX 75201", 0, 0, "COORDINATES_INVALID"),
    ("100 Main St, Dallas, TX 75201", 123.0, 10.0, "COORDINATES_INVALID"),
    ("100 Oak Plaza Apartments, Dallas, TX", None, None, "UNIT_AMBIGUOUS"),
    ("100 Oak Plaza Apartments Unit 4B, Dallas, TX", None, None, "UNCORROBORATED"),
    ("12 Elm St, Dallas, TX 75201", 32.78, -96.8, "UNCORROBORATED"),
])
def test_location_quality(addr, lat, lon, state):
    from app.services.external_location_quality import assess_location

    assert assess_location(addr, lat, lon).state == state


# -- immutable observations and versioned assertions ------------------------------------------------

def test_observation_is_insert_only_and_hash_only(db_session):
    from app.models.external_search import ExternalObservation
    from app.services.external_evidence import record_observations
    from app.services.external_providers import ExternalCandidate

    cand = ExternalCandidate(source_id="rentcast", external_id="r-1", city="Dallas", exact_address="1 Secret St",
                             provider_contact="owner@example.com")
    assert record_observations(db_session, "rentcast", [cand], NOW) == 1
    assert record_observations(db_session, "rentcast", [cand], NOW) == 0          # same content: nothing new
    changed = ExternalCandidate(source_id="rentcast", external_id="r-1", city="Dallas", exact_address="1 Secret St",
                                provider_contact="owner@example.com", advertised_price_minor=90000)
    assert record_observations(db_session, "rentcast", [changed], NOW) == 1        # changed content: a new row
    rows = db_session.query(ExternalObservation).all()
    assert len(rows) == 2 and all(len(r.raw_hash) == 64 for r in rows)
    dump = " ".join(str(v) for r in rows for v in (r.source_id, r.source_listing_id, r.raw_hash))
    assert "Secret" not in dump and "example.com" not in dump


def test_availability_assertions_are_versioned_expire_and_flag_conflicts(db_session):
    from app.services.external_evidence import record_availability

    opp = _opp()
    db_session.add(opp)
    db_session.flush()
    a1 = record_availability(db_session, opp, "VERIFIED_AVAILABLE", source="PROVIDER", at=NOW)
    assert a1.version == 1 and a1.conflict_flag is False
    assert a1.expires_at - a1.confirmed_at == timedelta(seconds=settings.external_availability_confirmation_ttl_seconds)
    opp.listing_status = "INACTIVE"
    a2 = record_availability(db_session, opp, "VERIFIED_AVAILABLE", source="PROVIDER", at=NOW)
    assert a2.version == 2 and a2.conflict_flag is True            # "available" for a withdrawn listing
    a3 = record_availability(db_session, opp, "UNAVAILABLE", source="SOURCE_EVENT", at=NOW)
    assert a3.version == 3 and a3.expires_at is None


# -- delist purges every stored copy (T35) -----------------------------------------------------------

def test_take_down_purges_cached_copies(db_session):
    from app.models.external_search import ExternalListingCache
    from app.services import external_providers
    from app.services.external_providers import ExternalCandidate
    from app.services.source_events import take_down

    opp = _opp(source_listing_id="r-9")
    db_session.add(opp)
    for ext in ("r-9", "r-10"):
        db_session.add(ExternalListingCache(source_id="rentcast", city_key="dallas", external_id=ext,
                                            fetched_at=NOW, expires_at=NOW + timedelta(days=5)))
    db_session.flush()
    external_providers._cache[("rentcast", "dallas")] = (
        1e18, [ExternalCandidate(source_id="rentcast", external_id="r-9"), ExternalCandidate(source_id="rentcast", external_id="r-10")])
    try:
        take_down(db_session, opp, NOW)
        left = {r.external_id for r in db_session.query(ExternalListingCache).all()}
        assert left == {"r-10"}
        assert [c.external_id for c in external_providers._cache[("rentcast", "dallas")][1]] == ["r-10"]
        assert opp.availability_confirmed_at is None and opp.status == "BLOCKED"
    finally:
        external_providers.clear_cache()
