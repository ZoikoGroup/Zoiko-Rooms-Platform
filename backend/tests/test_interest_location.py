"""The admin's Interested rooms page says whether each room's location is genuine: an address that exists on the map
(Google) at building level is genuine (ZR-EXT-DQ-001 SS7.1; product decision)."""

from __future__ import annotations

import pytest

from app.models.external_location import ExternalLocationEvidence
from app.services import external_interest_admin as svc
from app.services import external_location_verification as locv
from app.services import location as loc

from tests.test_external_interests_admin import BASE, _ck, _pending, _setup, _signed_up  # noqa: F401

pytestmark = pytest.mark.usefixtures("external_activated")


def _geocoder(precision="ROOFTOP", house=None, found=True, country="US"):
    def run(address, country_code):
        if not found:
            return loc.ValidationResult("UNRESOLVED", loc.CanonicalAddress(country_code=country), provider="google")
        place = loc.CanonicalLocation(32.78, -96.8, precision, house_number_matched=house)
        return loc.ValidationResult("VALIDATED", loc.CanonicalAddress(country_code=country), location=place, provider="google")
    return run


# -- the plain-language answer ----------------------------------------------------------------------------------

def test_an_address_that_exists_on_the_map_is_genuine():
    assert svc.verdict_for("CORROBORATED", [])["verdict"] == "GENUINE"
    only_map = svc.verdict_for("GEOCODED_ONLY", ["LOCATION_UNCONFIRMED"])
    assert only_map["verdict"] == "GENUINE" and "exists on the map" in only_map["text"] and "not confirmed the room" in only_map["text"]
    assert svc.verdict_for("UNREVIEWED", [])["verdict"] == "NOT_CHECKED"


def test_a_failed_or_disputed_location_is_not_genuine_and_says_why():
    failed = svc.verdict_for("FAILED", ["HOUSE_NUMBER_MISMATCH"])
    assert failed["verdict"] == "NOT_GENUINE" and "house number does not match" in failed["text"]
    disputed = svc.verdict_for("DISPUTED", ["COORDINATE_MISMATCH"])
    assert disputed["verdict"] == "NOT_GENUINE" and "coordinates are far" in disputed["text"]


def test_an_unresolved_location_cannot_be_confirmed_and_says_why():
    v = svc.verdict_for("UNRESOLVED", ["LOCATION_UNIT_AMBIGUOUS"])
    assert v["verdict"] == "CANNOT_CONFIRM" and "many units" in v["text"]


# -- on the admin page -----------------------------------------------------------------------------------------

def test_the_list_says_not_checked_until_a_check_is_run_and_never_runs_one_itself(client, db_session, monkeypatch):
    called = []
    monkeypatch.setattr(locv, "_default_geocoder", lambda a, c: called.append(a))
    _signed_up(db_session, "a@example.test", "Ann Asker", i=1)
    _pending(db_session, "lead@example.test", i=2)
    body = client.get(BASE, cookies=_ck(db_session)).json()
    assert {i["location"]["verdict"] for i in body["interests"]} == {"NOT_CHECKED"} and not called  # no map quota on a list


def test_checking_a_signed_up_room_saves_the_answer(client, db_session, monkeypatch):
    monkeypatch.setattr(locv, "_default_geocoder", _geocoder(house=False))
    _, opp = _signed_up(db_session)
    ck = _ck(db_session)
    assert client.post(f"{BASE}/opp-{opp.id}/location-check", json={}, cookies=ck).status_code == 400  # needs the confirm marker
    res = client.post(f"{BASE}/opp-{opp.id}/location-check", json={"confirm": True}, cookies=ck).json()["location"]
    assert res["verdict"] == "NOT_GENUINE" and res["saved"] is True
    assert db_session.query(ExternalLocationEvidence).count() == 1
    listed = {i["key"]: i for i in client.get(BASE, cookies=ck).json()["interests"]}
    assert listed[f"opp-{opp.id}"]["location"]["verdict"] == "NOT_GENUINE"  # the list now shows the saved answer


def test_an_address_that_matches_the_map_is_genuine_but_not_corroborated_for_the_public_label(client, db_session, monkeypatch):
    monkeypatch.setattr(locv, "_default_geocoder", _geocoder("ROOFTOP"))
    _, opp = _signed_up(db_session)
    res = client.post(f"{BASE}/opp-{opp.id}/location-check", json={"confirm": True}, cookies=_ck(db_session)).json()["location"]
    assert res["verdict"] == "GENUINE"
    assert locv.location_state(db_session, opp)[0] == "GEOCODED_ONLY"  # the public "verified" label still needs a provider proof


def test_a_customer_who_has_not_signed_up_gets_an_answer_that_is_not_saved(client, db_session, monkeypatch):
    monkeypatch.setattr(locv, "_default_geocoder", _geocoder(found=False))
    _pending(db_session, "lead@example.test", i=3)
    ck = _ck(db_session)
    key = next(i["key"] for i in client.get(BASE, cookies=ck).json()["interests"] if i["stage"] == "WAITING_SIGNUP")
    res = client.post(f"{BASE}/{key}/location-check", json={"confirm": True}, cookies=ck).json()["location"]
    assert res["verdict"] == "NOT_GENUINE" and res["saved"] is False
    assert db_session.query(ExternalLocationEvidence).count() == 0


def test_a_map_service_that_is_down_is_cannot_confirm_never_genuine(client, db_session, monkeypatch):
    def down(address, country):
        raise loc.LocationUnavailable("down")

    monkeypatch.setattr(locv, "_default_geocoder", down)
    _, opp = _signed_up(db_session)
    res = client.post(f"{BASE}/opp-{opp.id}/location-check", json={"confirm": True}, cookies=_ck(db_session)).json()["location"]
    assert res["verdict"] == "CANNOT_CONFIRM" and "could not be used right now" in res["text"]


def test_the_location_check_is_admin_only_and_leaks_no_address(client, db_session, monkeypatch):
    monkeypatch.setattr(locv, "_default_geocoder", _geocoder("ROOFTOP"))
    _, opp = _signed_up(db_session)
    assert client.post(f"{BASE}/opp-{opp.id}/location-check", json={"confirm": True}).status_code == 401
    res = client.post(f"{BASE}/opp-{opp.id}/location-check", json={"confirm": True}, cookies=_ck(db_session))
    assert "Grand Lake" not in res.text and "32.78" not in res.text


# -- is the room available for rent? ----------------------------------------------------------------------------

def test_an_active_source_listing_is_only_advertised_never_available(client, db_session):
    _signed_up(db_session, "a@example.test", "Ann Asker", i=1)
    entry = client.get(BASE, cookies=_ck(db_session)).json()["interests"][0]
    assert entry["availability"]["state"] == "ADVERTISED"
    text = entry["availability"]["text"]
    assert "does not mean it is available" in text and "Only the owner can confirm" in text and "12 days" in text


def test_a_customer_who_has_not_signed_up_gets_the_same_honest_answer(client, db_session):
    _pending(db_session, "lead@example.test", i=2)
    entry = next(i for i in client.get(BASE, cookies=_ck(db_session)).json()["interests"] if i["stage"] == "WAITING_SIGNUP")
    assert entry["availability"]["state"] == "ADVERTISED"


def test_a_room_the_source_withdrew_reads_unavailable(client, db_session):
    _, opp = _signed_up(db_session)
    opp.listing_status = "INACTIVE"
    db_session.flush()
    entry = client.get(BASE, cookies=_ck(db_session)).json()["interests"][0]
    assert entry["availability"]["state"] == "UNAVAILABLE"


def test_a_fresh_owner_confirmation_reads_confirmed_and_a_stale_one_does_not(client, db_session):
    from datetime import datetime, timedelta, timezone

    _, opp = _signed_up(db_session)
    opp.room_availability, opp.availability_confirmed_at = "VERIFIED_AVAILABLE", datetime.now(timezone.utc)
    db_session.flush()
    ck = _ck(db_session)
    assert client.get(BASE, cookies=ck).json()["interests"][0]["availability"]["state"] == "CONFIRMED_BY_OWNER"
    opp.availability_confirmed_at = datetime.now(timezone.utc) - timedelta(hours=3)
    db_session.flush()
    assert client.get(BASE, cookies=ck).json()["interests"][0]["availability"]["state"] == "ADVERTISED"
