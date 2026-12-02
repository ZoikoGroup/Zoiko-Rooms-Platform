"""ZR-EXT-OC-002 (Document 02), part 3: the provider's emailed link works once (Q31) and a renter must have signed in
recently to authorize or release a disclosure (SS9.2 step-up)."""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.models.external_search import ProviderPortalSession
from app.services import provider_journey as journey
from tests.conftest import _make_user, auth_user_cookie
from tests.test_external_oc_controls import _ready, _release, outbox, world  # noqa: F401
from tests.test_external_release_api import BASE, _grant, _ready_case
from tests.test_provider_journey import PORTAL, _opportunity, _request

pytestmark = pytest.mark.usefixtures("external_activated")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    """One source that allows both the provider outreach path and the introduction release path."""
    from app.services.source_rights_registry import registry

    monkeypatch.setattr(settings, "esign_webhook_secret", "test-esign-secret")
    registry._cache = {"s1": {"source_id": "s1", "tier": "B", "allow_fallback": True, "allow_direct_contact": True,
                              "masking_permitted": True, "is_active": True, "outreach_channels": ["EMAIL"],
                              "acquisition_mode": "LICENSED_API", "permitted_fields": ["approx_location"]}}
    yield
    registry._cache = None


def _invite(client, db_session):
    renter = _make_user(db_session)
    po = _request(client, db_session, renter, _opportunity(db_session))
    return po, journey.provider_links(po.id)["token"]


# -- the emailed link works once -------------------------------------------------------------------

def test_the_emailed_link_is_exchanged_once_for_a_session(client, db_session):
    po, invite = _invite(client, db_session)
    first = client.post(f"{PORTAL}/exchange", json={"token": invite})
    assert first.status_code == 200
    session = first.json()["session_token"]
    assert session.startswith(journey.SESSION_PREFIX)
    assert client.post(f"{PORTAL}/request", json={"token": session}).status_code == 200


def test_q31_a_forwarded_copy_of_the_link_gets_nothing(client, db_session):
    _, invite = _invite(client, db_session)
    assert client.post(f"{PORTAL}/exchange", json={"token": invite}).status_code == 200
    second = client.post(f"{PORTAL}/exchange", json={"token": invite})          # someone else, later
    assert second.status_code == 409 and "already been used" in second.json()["detail"]


def test_the_emailed_link_cannot_read_or_act_on_the_request_directly(client, db_session):
    _, invite = _invite(client, db_session)
    for path, body in ((f"{PORTAL}/request", {}), (f"{PORTAL}/release", {}), (f"{PORTAL}/messages", {"body": "hi"}),
                       (f"{PORTAL}/respond", {"decision": "DECLINE"})):
        assert client.post(path, json={"token": invite, **body}).status_code == 403, path


def test_opting_out_always_works_from_the_emailed_link_even_after_it_was_used(client, db_session):
    po, invite = _invite(client, db_session)
    assert client.post(f"{PORTAL}/exchange", json={"token": invite}).status_code == 200
    assert client.post(f"{PORTAL}/opt-out", json={"token": invite}).status_code == 200
    assert journey.is_suppressed(db_session, po.opportunity) is True


def test_only_hashes_are_stored_and_a_forged_or_expired_token_is_refused(client, db_session, monkeypatch):
    _, invite = _invite(client, db_session)
    session = client.post(f"{PORTAL}/exchange", json={"token": invite}).json()["session_token"]
    row = db_session.query(ProviderPortalSession).one()
    assert invite not in (row.invite_hash, row.session_hash) and session not in (row.invite_hash, row.session_hash)
    assert len(row.invite_hash) == 64 and len(row.session_hash) == 64
    assert client.post(f"{PORTAL}/request", json={"token": "ps_forged-token"}).status_code == 403
    monkeypatch.setattr(settings, "provider_session_ttl_hours", 0)               # a session that has already ended
    _, invite2 = _invite_again(client, db_session)
    ended = client.post(f"{PORTAL}/exchange", json={"token": invite2}).json()["session_token"]
    assert client.post(f"{PORTAL}/request", json={"token": ended}).status_code == 403


def _invite_again(client, db_session):
    from app.models.external_search import ExternalOpportunity

    opp = ExternalOpportunity(market_code="GB", external_opportunity_id="ext_journey2", source_id="s1",
                              status="EXTERNAL_DISCOVERED", approx_location="Leeds", room_type="Studio")
    db_session.add(opp)
    db_session.flush()
    renter = _make_user(db_session, email="renter2@test.com")
    po = _request(client, db_session, renter, opp)
    return po, journey.provider_links(po.id)["token"]


# -- step-up before a disclosure --------------------------------------------------------------------

def _stale(monkeypatch):
    """Make every session look an hour old without touching the real clock the rest of the app uses."""
    import time as _time

    real = _time.time
    monkeypatch.setattr("app.api.step_up.time.time", lambda: real() + 3600)


def test_a_session_that_is_not_recent_cannot_authorize_a_disclosure(client, world, monkeypatch):
    _ready_case(client, world)
    _stale(monkeypatch)
    res = _grant(client, world)
    assert res.status_code == 403 and res.json()["detail"]["code"] == "STEP_UP_REQUIRED"


def test_a_session_that_is_not_recent_cannot_release_either(client, world, outbox, monkeypatch):
    pid = _ready(client, world)
    _stale(monkeypatch)
    res = _release(client, world, pid, "step-up-rel-001")
    assert res.status_code == 403 and res.json()["detail"]["code"] == "STEP_UP_REQUIRED"
    assert outbox == []


def test_confirming_the_password_gives_a_fresh_session_that_is_accepted(client, world, monkeypatch):
    _ready_case(client, world)
    _, user, case, _ = world
    cookies = auth_user_cookie(user)
    assert client.post("/api/users/step-up", json={"password": "wrong"}, cookies=cookies).status_code == 401
    ok = client.post("/api/users/step-up", json={"password": "password123"}, cookies=cookies)
    assert ok.status_code == 200 and "zoiko_user_token" in ok.headers.get("set-cookie", "")
    fresh = {"zoiko_user_token": ok.cookies.get("zoiko_user_token")}
    res = client.post(f"{BASE}/cases/{case.id}/permissions", cookies=fresh,
                      json={"provider_ref": "prov-1", "field_set": ["name"]})
    assert res.status_code == 201, res.text


def test_step_up_needs_a_signed_in_user(client):
    assert client.post("/api/users/step-up", json={"password": "password123"}).status_code == 401
