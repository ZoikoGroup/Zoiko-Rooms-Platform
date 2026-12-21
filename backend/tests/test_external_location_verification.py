"""Location-based verification of an external room (ZR-EXT-DQ-001 SS4.1, SS7.1; ZR-EXT-GATE-003 G03, C18, C19).

A geocode is a claim, not proof. A room's property is corroborated only by an EXACT geocode plus a provider-linked
proof; a verified provider does not verify the property; a failing or conflicting item wins."""

from __future__ import annotations

from datetime import datetime, timezone
from itertools import count

import pytest

from app.core.config import settings
from app.models.external_location import ExternalLocationEvidence
from app.models.external_search import ExternalOpportunity
from app.services import external_location_verification as locv
from app.services import location as loc
from app.services.external_search_crypto import encrypt_optional
from app.services.external_trust_state import describe

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
HOUSE = "5500 Grand Lake Dr, San Antonio, TX 78244"
_ids = count(1)


def _geocoder(precision="ROOFTOP", *, lat=29.45, lon=-98.35, country="US", house=None, status="VALIDATED",
              geocode_status="RESOLVED", found=True):
    def run(address, country_code):
        if not found:
            return loc.ValidationResult("UNRESOLVED", loc.CanonicalAddress(country_code=country), provider="google")
        place = loc.CanonicalLocation(lat, lon, precision, geocode_status=geocode_status, house_number_matched=house)
        return loc.ValidationResult(status, loc.CanonicalAddress(country_code=country), location=place, provider="google")
    return run


def _opp(db, *, address=HOUSE, raw=None, market="US", canonical=None):
    n = next(_ids)
    opp = ExternalOpportunity(
        external_opportunity_id=f"ext_loc_{n}", source_id="rentcast", status="EXTERNAL_DISCOVERED", market_code=market,
        approx_location="San Antonio", room_type="Private room", verification_status="NOT_VERIFIED_BY_ZOIKO_ROOMS",
        discovered_at=NOW, exact_address_encrypted=encrypt_optional(address), raw_data=raw, canonical_key=canonical,
        dedupe_hash=f"{n:064d}", inventory_scope="ROOM",
    )
    db.add(opp)
    db.flush()
    return opp


def _verify(db, opp, geocoder, actor="ops"):
    return locv.verify_geocode(db, opp, actor=actor, geocoder=geocoder)


# -- one address, judged -----------------------------------------------------------------------------------------

def test_a_rooftop_match_is_an_exact_pass(db_session):
    row = _verify(db_session, _opp(db_session), _geocoder("ROOFTOP"))
    assert (row.kind, row.result, row.precision) == ("GEOCODE_EXACT", "PASS", "ROOFTOP")


@pytest.mark.parametrize("precision, reason", [("STREET", "STREET_LEVEL_ONLY"), ("APPROXIMATE", "POSTAL_CENTROID")])
def test_a_street_or_centroid_match_is_fuzzy_and_never_a_pass(db_session, precision, reason):
    row = _verify(db_session, _opp(db_session), _geocoder(precision))
    assert (row.kind, row.result) == ("GEOCODE_FUZZY", "INCONCLUSIVE") and reason in row.reasons


def test_geocode_not_found_fails(db_session):
    row = _verify(db_session, _opp(db_session), _geocoder(found=False))
    assert row.result == "FAIL" and "GEOCODE_NOT_FOUND" in row.reasons


def test_the_wrong_house_number_or_country_fails(db_session):
    assert "HOUSE_NUMBER_MISMATCH" in _verify(db_session, _opp(db_session), _geocoder(house=False)).reasons
    assert "COUNTRY_MISMATCH" in _verify(db_session, _opp(db_session), _geocoder(country="GB")).reasons


def test_an_ambiguous_geocode_is_inconclusive(db_session):
    row = _verify(db_session, _opp(db_session), _geocoder(geocode_status="AMBIGUOUS"))
    assert row.result == "INCONCLUSIVE" and "GEOCODE_AMBIGUOUS" in row.reasons


def test_a_geocoder_that_is_down_is_inconclusive_never_a_pass(db_session):
    def down(address, country):
        raise loc.LocationUnavailable("provider unreachable")

    row = _verify(db_session, _opp(db_session), down)
    assert row.result == "INCONCLUSIVE" and row.reasons == ["GEOCODER_UNAVAILABLE"]

    def broken(address, country):
        raise RuntimeError("boom")

    assert _verify(db_session, _opp(db_session), broken).reasons == ["GEOCODER_ERROR"]


def test_a_multi_unit_building_with_no_unit_cannot_place_a_room(db_session):  # C19
    called = []
    opp = _opp(db_session, address="100 Oak Plaza Apartments, Dallas, TX")
    row = _verify(db_session, opp, lambda a, c: called.append(a))
    assert row.result == "INCONCLUSIVE" and row.reasons == ["LOCATION_UNIT_AMBIGUOUS"] and not called  # no quota spent


def test_an_area_only_or_missing_address_is_not_geocoded(db_session):
    assert _verify(db_session, _opp(db_session, address="Dallas"), _geocoder()).reasons == ["LOCATION_AREA_ONLY"]
    assert _verify(db_session, _opp(db_session, address=None), _geocoder()).result == "FAIL"


def test_a_source_point_far_from_the_geocode_is_a_conflict(db_session):  # C18
    raw = {"source_latitude": 29.90, "source_longitude": -98.35}  # tens of km away
    row = _verify(db_session, _opp(db_session, raw=raw), _geocoder("ROOFTOP"))
    assert row.result == "CONFLICT" and row.reasons == ["COORDINATE_MISMATCH"]


def test_a_source_point_close_to_the_geocode_agrees(db_session):
    raw = {"source_latitude": 29.4501, "source_longitude": -98.3501}
    assert _verify(db_session, _opp(db_session, raw=raw), _geocoder("ROOFTOP")).result == "PASS"


def test_impossible_source_coordinates_fail(db_session):
    raw = {"source_latitude": 0.0, "source_longitude": 0.0}
    assert _verify(db_session, _opp(db_session, raw=raw), _geocoder()).result == "FAIL"


# -- the property is corroborated only by two independent kinds of proof ---------------------------------------

def test_no_evidence_is_unreviewed(db_session):
    assert locv.location_state(db_session, _opp(db_session))[0] == "UNREVIEWED"


def test_an_exact_geocode_alone_is_not_corroboration(db_session):  # SS7.1: geocoding is not an existence attestation
    opp = _opp(db_session)
    _verify(db_session, opp, _geocoder("ROOFTOP"))
    state, reasons = locv.location_state(db_session, opp)
    assert state == "GEOCODED_ONLY" and "LOCATION_UNCONFIRMED" in reasons and "NO_PROVIDER_LINKED_EVIDENCE" in reasons


def test_provider_evidence_alone_without_an_exact_geocode_is_not_corroboration(db_session):
    opp = _opp(db_session)
    locv.record_provider_evidence(db_session, opp, kind="AUTHENTICATED_VIEWING", artifact_ref="visit-9", actor="ops")
    assert locv.location_state(db_session, opp)[0] == "UNRESOLVED"


@pytest.mark.parametrize("kind", list(locv.PROVIDER_KINDS))
def test_exact_geocode_plus_any_provider_linked_proof_corroborates(db_session, kind):
    opp = _opp(db_session)
    _verify(db_session, opp, _geocoder("ROOFTOP"))
    locv.record_provider_evidence(db_session, opp, kind=kind, artifact_ref="doc-1", actor="ops")
    assert locv.location_state(db_session, opp) == ("CORROBORATED", [])


def test_a_fuzzy_geocode_plus_proof_still_does_not_corroborate(db_session):
    opp = _opp(db_session)
    _verify(db_session, opp, _geocoder("STREET"))
    locv.record_provider_evidence(db_session, opp, kind="PROVIDER_ROOM_LINK", artifact_ref="doc-1", actor="ops")
    assert locv.location_state(db_session, opp)[0] == "UNRESOLVED"


def test_a_later_conflict_or_failure_wins_over_earlier_proof(db_session):
    opp = _opp(db_session, raw={"source_latitude": 29.90, "source_longitude": -98.35})
    locv.record_provider_evidence(db_session, opp, kind="GEOTAGGED_CAPTURE", artifact_ref="img-1", actor="ops")
    _verify(db_session, opp, _geocoder("ROOFTOP"))
    assert locv.location_state(db_session, opp)[0] == "DISPUTED"
    other = _opp(db_session)
    locv.record_provider_evidence(db_session, other, kind="GEOTAGGED_CAPTURE", artifact_ref="img-2", actor="ops")
    _verify(db_session, other, _geocoder(house=False))
    assert locv.location_state(db_session, other)[0] == "FAILED"


def test_a_newer_geocode_replaces_an_older_one(db_session):
    opp = _opp(db_session)
    _verify(db_session, opp, _geocoder(house=False))
    assert locv.location_state(db_session, opp)[0] == "FAILED"
    _verify(db_session, opp, _geocoder("ROOFTOP"))
    assert locv.location_state(db_session, opp)[0] == "GEOCODED_ONLY"


def test_provider_evidence_needs_a_known_kind_and_a_reference(db_session):
    opp = _opp(db_session)
    with pytest.raises(ValueError):
        locv.record_provider_evidence(db_session, opp, kind="TRUST_ME", artifact_ref="x", actor="ops")
    with pytest.raises(ValueError):
        locv.record_provider_evidence(db_session, opp, kind="PROVIDER_ROOM_LINK", artifact_ref="  ", actor="ops")


# -- privacy ---------------------------------------------------------------------------------------------------

def test_the_private_point_is_encrypted_and_the_public_gets_only_an_approximate_location(db_session):
    opp = _opp(db_session)
    _verify(db_session, opp, _geocoder("ROOFTOP", lat=29.451234, lon=-98.351234))
    row = db_session.query(ExternalLocationEvidence).one()
    assert row.private_location_encrypted and "29.451234" not in row.private_location_encrypted
    view = locv.describe_location(db_session, opp)
    assert view["publicPrecision"] == "APPROXIMATE" and view["privateLocationHeld"] is True
    assert "29.45" not in str(view) and HOUSE not in str(view)


def test_evidence_rows_hold_a_hash_of_the_artifact_not_the_artifact(db_session):
    opp = _opp(db_session)
    locv.record_provider_evidence(db_session, opp, kind="LISTING_AUTHORITY_DOCUMENT", artifact_ref="vault://secret-lease.pdf", actor="ops")
    row = db_session.query(ExternalLocationEvidence).one()
    assert len(row.evidence_hash) == 64 and "secret-lease" not in str(row.__dict__)


# -- one building cannot be in two places ----------------------------------------------------------------------

def test_the_same_building_verified_in_two_places_is_reported_not_merged(db_session):
    a = _opp(db_session, canonical="bldg-1")
    b = _opp(db_session, canonical="bldg-1")
    c = _opp(db_session, canonical="bldg-1")
    _verify(db_session, a, _geocoder("ROOFTOP", lat=29.45, lon=-98.35))
    _verify(db_session, b, _geocoder("ROOFTOP", lat=29.4501, lon=-98.3501))
    _verify(db_session, c, _geocoder("ROOFTOP", lat=30.50, lon=-97.0))
    assert locv.cross_listing_conflicts(db_session, a) == [c.id]
    assert sorted(locv.cross_listing_conflicts(db_session, c)) == sorted([a.id, b.id])
    assert locv.cross_listing_conflicts(db_session, _opp(db_session)) == []


# -- the trust state follows the evidence, not the provider -----------------------------------------------------

def _rule():
    return {"source_id": "rentcast", "tier": "B", "allow_fallback": True, "masking_permitted": True, "is_active": True,
            "acquisition_mode": "LICENSED_API", "territories": ["US"], "permitted_fields": ["approx_location"],
            "cache_ttl_seconds": 86400, "allow_direct_contact": True}


def _described(db, opp, monkeypatch):
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)
    return describe(opp, _rule(), NOW, location_state=locv.location_state(db, opp)[0])


def test_a_verified_provider_does_not_verify_the_property(db_session, monkeypatch):
    opp = _opp(db_session)
    opp.verification_status = "VERIFIED_AUTHORITY"
    d = _described(db_session, opp, monkeypatch)
    assert d["authorityEvidence"] == "VERIFIED" and d["propertyEvidence"] == "UNREVIEWED"
    assert d["displayState"] == "PUBLIC_UNVERIFIED" and "NO_PROPERTY_EVIDENCE" in d["reasonCodes"]


def test_verified_partner_needs_location_evidence_and_authority_together(db_session, monkeypatch):
    opp = _opp(db_session)
    opp.verification_status = "VERIFIED_AUTHORITY"
    _verify(db_session, opp, _geocoder("ROOFTOP"))
    locv.record_provider_evidence(db_session, opp, kind="LISTING_AUTHORITY_DOCUMENT", artifact_ref="doc", actor="ops")
    d = _described(db_session, opp, monkeypatch)
    assert d["propertyEvidence"] == "CORROBORATED" and d["displayState"] == "VERIFIED_PARTNER"
    assert d["availability"] != "PROVIDER_CONFIRMED" and d["bookable"] is False


def test_corroborated_location_without_authority_is_still_unverified(db_session, monkeypatch):
    opp = _opp(db_session)
    _verify(db_session, opp, _geocoder("ROOFTOP"))
    locv.record_provider_evidence(db_session, opp, kind="GEOTAGGED_CAPTURE", artifact_ref="img", actor="ops")
    d = _described(db_session, opp, monkeypatch)
    assert d["propertyEvidence"] == "CORROBORATED" and d["displayState"] == "PUBLIC_UNVERIFIED"


def test_a_failed_location_shows_in_the_trust_state(db_session, monkeypatch):
    opp = _opp(db_session)
    _verify(db_session, opp, _geocoder(house=False))
    assert _described(db_session, opp, monkeypatch)["propertyEvidence"] == "FAILED"


# -- the summary and the operator API -------------------------------------------------------------------------------

def test_the_summary_counts_candidates_by_state(db_session):
    a, b = _opp(db_session), _opp(db_session)
    _verify(db_session, a, _geocoder("ROOFTOP"))
    _verify(db_session, b, _geocoder(house=False))
    _opp(db_session)  # no evidence: not counted
    assert locv.summary(db_session) == {"GEOCODED_ONLY": 1, "FAILED": 1}


BASE = "/internal/v1/external-candidates"


@pytest.fixture
def api(client, db_session):
    """Calls as a signed-in super admin. ``actor`` is the admin's email: each distinct actor is a distinct account."""
    from tests.conftest import _make_admin, auth_admin_cookie

    counter = iter(range(1000))
    admins: dict[str, object] = {}

    def call(method, path, body=None, *, actor="ops-1@test.com", role="super_admin", key=True):
        headers = {}
        cookies = None
        if actor is not None:
            if (actor, role) not in admins:
                admins[(actor, role)] = _make_admin(db_session, email=actor if "@" in actor else f"{actor}@test.com", role=role)
            cookies = auth_admin_cookie(admins[(actor, role)])
        if key is True and method == "post":
            headers["Idempotency-Key"] = f"key-{next(counter):08d}"
        elif isinstance(key, str):
            headers["Idempotency-Key"] = key
        return client.request(method.upper(), path, json=body, headers=headers, cookies=cookies)

    return call


def test_the_location_api_needs_a_signed_in_super_admin(api):
    assert api("get", f"{BASE}/1/location", actor=None).status_code == 401
    assert api("post", f"{BASE}/1/location/geocode", {}, actor=None).status_code == 401
    assert api("get", f"{BASE}/1/location", actor="plain@test.com", role="admin").status_code == 403


def test_the_api_geocodes_records_proof_and_reports_state_without_the_private_point(api, db_session, monkeypatch):
    opp = _opp(db_session)
    monkeypatch.setattr(locv, "_default_geocoder", _geocoder("ROOFTOP", lat=29.451234, lon=-98.351234))
    first = api("post", f"{BASE}/{opp.id}/location/geocode", {})
    assert first.status_code == 200 and first.json()["state"] == "GEOCODED_ONLY"
    proof = api("post", f"{BASE}/{opp.id}/location/evidence", {"kind": "AUTHENTICATED_VIEWING", "artifact_ref": "visit-1"})
    assert proof.status_code == 201 and proof.json()["state"] == "CORROBORATED"
    shown = api("get", f"{BASE}/{opp.id}/location")
    assert shown.status_code == 200 and shown.json()["state"] == "CORROBORATED"
    assert "29.451234" not in shown.text and HOUSE not in shown.text
    assert api("get", f"{BASE}/location-summary").json()["byState"] == {"CORROBORATED": 1}


def test_the_api_refuses_an_unknown_evidence_kind(api, db_session):
    opp = _opp(db_session)
    bad = api("post", f"{BASE}/{opp.id}/location/evidence", {"kind": "TRUST_ME", "artifact_ref": "x"})
    assert bad.status_code == 409 and bad.json()["detail"]["refused"] == "EVIDENCE_REFUSED"


def test_the_api_404s_for_an_unknown_candidate(api):
    assert api("get", f"{BASE}/9999/location").status_code == 404


def test_split_unit_takes_the_unit_out_of_the_street_line():
    from app.services.external_location_verification import split_unit

    assert split_unit("3129 High St, Unit 9, Palmer, MA 01069") == ("3129 High St, Palmer, MA 01069", "Unit 9")
    assert split_unit("5 Oak Ave #12, Austin, TX 78701") == ("5 Oak Ave, Austin, TX 78701", "#12")
    assert split_unit("1 Main St, Palmer") == ("1 Main St, Palmer", "")
