"""Public website card -> signed-in renter's opportunity (sealed handle + claim).

The visitor's card carries no provider contact; a signed-in renter exchanges
the opaque handle for an opportunity they own, then uses the existing
consent-gated contact flow."""

from __future__ import annotations

import time

import pytest

from app.models.external_search import ExternalOpportunity
from app.schemas.external_search import ExternalCard
from app.services import website_card_handle as wch
from app.services.external_providers import ExternalCandidate
from app.services.source_rights_registry import registry
from tests.conftest import _make_user, auth_user_cookie
from tests.test_public_room_search import DEMO_RULE, URL, _flags

CLAIM = "/api/users/external-release/claim-card"


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    from app.core.config import settings
    registry._cache = None
    monkeypatch.setattr(settings, "public_room_search_rate_limit_max", 1000)
    yield
    registry._cache = None


def _card(**kw):
    base = dict(source_id="demo", source_tier="B", title="Room in Leeds", location_city="Leeds",
                location_country="United Kingdom", rent_monthly=700, currency="GBP")
    return ExternalCard(**{**base, **kw})


def _cand():
    return ExternalCandidate(source_id="demo", external_id="x-1", city="Leeds", country="GB",
                             room_type="PRIVATE_ROOM", advertised_price_minor=70000, currency="GBP",
                             price_period="MONTH", source_url="https://example.test/listing/1",
                             exact_address="1 Secret Street", provider_name="Acme Lettings",
                             provider_contact="agent@acme.test")


# --- handle -----------------------------------------------------------------


def test_handle_round_trip_and_is_opaque():
    handle = wch.seal(_card(), _cand())
    for secret in ("agent@acme.test", "1 Secret Street", "example.test", "Acme"):
        assert secret not in handle  # encrypted: the browser can't read it
    card, cand, opp_id = wch.open_handle(handle)
    assert card.title == "Room in Leeds" and cand.provider_contact == "agent@acme.test" and opp_id is None


def test_expired_tampered_or_forged_handle_is_rejected():
    handle = wch.seal(_card(), _cand())
    with pytest.raises(wch.HandleInvalid):
        wch.open_handle(handle, now=time.time() + wch.HANDLE_TTL_SECONDS + 5)
    with pytest.raises(wch.HandleInvalid):
        wch.open_handle(handle[:-4] + "AAAA")
    with pytest.raises(wch.HandleInvalid):
        wch.open_handle('{"v":1,"exp":9999999999,"card":{},"cand":null}')  # plaintext is never accepted


# --- website search + claim ---------------------------------------------------


def test_website_search_returns_one_handle_per_card_without_private_data(client, db_session, external_activated):
    _flags(db_session, **{"external.public_search_fallback": True})
    registry._cache = dict(DEMO_RULE)
    body = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()
    assert len(body["external_handles"]) == len(body["external_matches"]) >= 1
    card = body["external_matches"][0]
    assert not {"provider_contact", "source_url", "exact_address", "source_id"} & set(card)


def test_each_card_has_a_stable_opaque_ref_so_the_same_room_is_found_again_after_sign_in(client, db_session, external_activated):
    """A visitor who clicked a room, signed in and searched again gets fresh handles; the ref is how the page
    recognises the SAME room. It must not change between searches and must reveal nothing."""
    _flags(db_session, **{"external.public_search_fallback": True})
    registry._cache = dict(DEMO_RULE)
    first = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()
    second = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()
    assert len(first["external_refs"]) == len(first["external_matches"]) >= 1
    assert all(len(r) == 16 and r.isalnum() for r in first["external_refs"]), first["external_refs"]
    assert first["external_refs"] == second["external_refs"]  # stable across searches
    assert first["external_handles"] != second["external_handles"]  # handles are fresh each time
    assert len(set(first["external_refs"])) == len(first["external_refs"])  # one per room


def test_card_ref_is_keyed_and_reveals_nothing(monkeypatch):
    from app.api.routes.public_room_search import card_ref
    from app.core.config import settings

    cand = _cand()
    ref = card_ref(cand)
    assert ref and "demo" not in ref and "x-1" not in ref and cand.dedupe_hash[:16] != ref
    assert card_ref(_cand()) == ref and card_ref(None) == "" and card_ref(object()) == ""
    monkeypatch.setattr(settings, "jwt_secret", "another-secret-" * 4)
    assert card_ref(cand) != ref  # server-only key: not computable from the listing alone


def test_claim_creates_owned_opportunity_without_contacting_anyone(client, db_session):
    user = _make_user(db_session, email="claimer@example.test")
    before = db_session.query(ExternalOpportunity).count()
    res = client.post(CLAIM, json={"handle": wch.seal(_card(), _cand())}, cookies=auth_user_cookie(user))
    assert res.status_code == 200, res.text
    opp = db_session.get(ExternalOpportunity, res.json()["opportunity_id"])
    assert opp.discovered_by_user_id == user.id and opp.source_id == "demo"
    assert opp.status == "EXTERNAL_DISCOVERED" and opp.verification_status == "NOT_VERIFIED_BY_ZOIKO_ROOMS"
    assert opp.provider_contact_encrypted and "agent@acme.test" not in opp.provider_contact_encrypted
    assert db_session.query(ExternalOpportunity).count() == before + 1


def test_claiming_the_same_card_twice_returns_the_same_opportunity(client, db_session):
    user = _make_user(db_session, email="claimer2@example.test")
    first = client.post(CLAIM, json={"handle": wch.seal(_card(), _cand())}, cookies=auth_user_cookie(user)).json()
    again = client.post(CLAIM, json={"handle": wch.seal(_card(), _cand())}, cookies=auth_user_cookie(user)).json()
    assert first["opportunity_id"] == again["opportunity_id"]


def test_claim_needs_login_and_a_valid_handle(client, db_session):
    assert client.post(CLAIM, json={"handle": "x" * 40}).status_code == 401
    user = _make_user(db_session, email="claimer3@example.test")
    assert client.post(CLAIM, json={"handle": "x" * 40}, cookies=auth_user_cookie(user)).status_code == 410


def test_another_user_cannot_contact_a_claimed_opportunity(client, db_session):
    owner = _make_user(db_session, email="owner-claim@example.test")
    other = _make_user(db_session, email="other-claim@example.test")
    opp_id = client.post(CLAIM, json={"handle": wch.seal(_card(), _cand())},
                         cookies=auth_user_cookie(owner)).json()["opportunity_id"]
    res = client.post(f"/api/users/external-search/opportunities/{opp_id}/contact",
                      json={"message": "hello", "consent_fields": ["desired_area"]},
                      cookies=auth_user_cookie(other))
    assert res.status_code in (403, 404)
