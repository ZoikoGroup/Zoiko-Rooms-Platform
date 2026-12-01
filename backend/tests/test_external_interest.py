"""A visitor's interest in an external room before they have an account: captured with a notice, linked to the
right account only with proof, wiped when linked or expired. No provider is ever contacted."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.external_search import ExternalOpportunity, ExternalPendingInterest, ProviderOutreach
from app.schemas.external_search import ExternalCard
from app.services import external_interest as interest
from app.services import website_card_handle as wch
from app.services.external_providers import ExternalCandidate

from tests.conftest import _make_user, auth_user_cookie

CAPTURE = "/api/public/external-interest"
CLAIM = "/api/users/external-interest/claim"
EMAIL = "visitor@example.test"


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(settings, "external_interest_capture_enabled", True)
    monkeypatch.setattr(settings, "external_interest_ttl_days", 7)
    monkeypatch.setattr(settings, "external_interest_rate_limit_max", 100)


def _card(**kw):
    base = dict(source_id="demo", source_tier="B", title="Room in Leeds", location_city="Leeds",
                location_country="GB", rent_monthly=700, currency="GBP", room_type="PRIVATE_ROOM")
    return ExternalCard(**{**base, **kw})


def _cand(i: int = 1):
    return ExternalCandidate(source_id="demo", external_id=f"x-{i}", city="Leeds", country="GB",
                             room_type="PRIVATE_ROOM", advertised_price_minor=70000, currency="GBP",
                             price_period="MONTH", source_url="https://example.test/listing/1",
                             exact_address="1 Secret Street", provider_name="Acme Lettings",
                             provider_contact="agent@acme.test")


def _body(i: int = 1, **kw):
    base = {"handle": wch.seal(_card(), _cand(i)), "email": EMAIL, "phone": "+44 7700 900123", "notice_accepted": True}
    base.update(kw)
    return base


def _verified_user(db, email=EMAIL, verified=True):
    user = _make_user(db, email=email)
    user.email_verified = verified
    db.flush()
    return user


def test_the_notice_says_what_is_kept_and_for_how_long(client):
    body = client.get(f"{CAPTURE}/notice").json()
    assert body["enabled"] is True and "7 days" in body["text"]
    assert "Nothing is shared with the provider" in body["text"]


def test_capture_saves_the_interest_encrypted_and_contacts_nobody(client, db_session):
    res = client.post(CAPTURE, json=_body())
    assert res.status_code == 200, res.text
    assert len(res.json()["secret"]) >= 20
    row = db_session.scalar(select(ExternalPendingInterest))
    assert row.area == "Leeds" and row.notice_version == interest.NOTICE_VERSION and row.claimed_at is None
    stored = " ".join(str(v) for v in (row.email_encrypted, row.phone_encrypted, row.payload_encrypted, row.secret_hash))
    for private in (EMAIL, "7700", "agent@acme.test", "Secret Street", "Acme", res.json()["secret"]):
        assert private not in stored
    assert db_session.query(ProviderOutreach).count() == 0 and db_session.query(ExternalOpportunity).count() == 0


@pytest.mark.parametrize("change,code", [
    ({"notice_accepted": False}, 400),
    ({"email": "not-an-email"}, 422),
    ({"phone": "12"}, 422),
    ({"phone": "abcdefghij"}, 422),
    ({"handle": "x" * 40}, 410),
])
def test_capture_refuses_bad_requests_and_stores_nothing(client, db_session, change, code):
    assert client.post(CAPTURE, json=_body(**change)).status_code == code
    assert db_session.scalar(select(ExternalPendingInterest)) is None


def test_capture_can_be_switched_off_and_is_rate_limited(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "external_interest_rate_limit_max", 2)
    assert [client.post(CAPTURE, json=_body(i)).status_code for i in (1, 2, 3)] == [200, 200, 429]
    monkeypatch.setattr(settings, "external_interest_capture_enabled", False)
    assert client.post(CAPTURE, json=_body()).status_code == 404


def test_the_same_person_and_room_keeps_one_row_with_a_fresh_secret(client, db_session):
    first = client.post(CAPTURE, json=_body()).json()["secret"]
    second = client.post(CAPTURE, json=_body()).json()["secret"]
    assert first != second and db_session.query(ExternalPendingInterest).count() == 1
    user = _verified_user(db_session, verified=False)
    old = client.post(CLAIM, json={"secrets": [first]}, cookies=auth_user_cookie(user)).json()
    assert old["claimed"] == [] and old["awaiting_email_confirmation"] == 1  # the old secret no longer proves anything
    new = client.post(CLAIM, json={"secrets": [second]}, cookies=auth_user_cookie(user)).json()
    assert len(new["claimed"]) == 1


def test_signing_up_in_the_same_browser_links_the_room_and_wipes_the_details(client, db_session):
    secret = client.post(CAPTURE, json=_body()).json()["secret"]
    user = _verified_user(db_session, verified=False)  # just signed up: email not confirmed yet
    res = client.post(CLAIM, json={"secrets": [secret]}, cookies=auth_user_cookie(user))
    assert res.status_code == 200, res.text
    claimed = res.json()["claimed"]
    assert len(claimed) == 1 and res.json()["awaiting_email_confirmation"] == 0
    opp = db_session.get(ExternalOpportunity, claimed[0]["opportunity_id"])
    assert opp.discovered_by_user_id == user.id and opp.verification_status == "NOT_VERIFIED_BY_ZOIKO_ROOMS"
    assert claimed[0]["card"]["location_city"] == "Leeds"
    assert not {"provider_contact", "exact_address", "source_url", "source_id"} & set(claimed[0]["card"])
    row = db_session.scalar(select(ExternalPendingInterest))
    assert row.claimed_by_user_id == user.id and row.claimed_at is not None
    assert row.email_encrypted is None and row.phone_encrypted is None and row.payload_encrypted is None
    assert row.secret_hash is None
    assert db_session.query(ProviderOutreach).count() == 0  # nobody is contacted by linking
    again = client.post(CLAIM, json={"secrets": [secret]}, cookies=auth_user_cookie(user)).json()
    assert again == {"claimed": [], "awaiting_email_confirmation": 0}


def test_another_device_needs_a_confirmed_email(client, db_session):
    client.post(CAPTURE, json=_body())
    user = _verified_user(db_session, verified=False)
    res = client.post(CLAIM, json={"secrets": []}, cookies=auth_user_cookie(user)).json()
    assert res["claimed"] == [] and res["awaiting_email_confirmation"] == 1
    assert db_session.scalar(select(ExternalPendingInterest)).email_encrypted is not None  # kept for later
    user.email_verified = True
    db_session.flush()
    res = client.post(CLAIM, json={"secrets": []}, cookies=auth_user_cookie(user)).json()
    assert len(res["claimed"]) == 1


def test_a_stranger_cannot_pick_up_someone_elses_interest(client, db_session):
    secret = client.post(CAPTURE, json=_body()).json()["secret"]
    other = _verified_user(db_session, email="someone-else@example.test", verified=True)
    res = client.post(CLAIM, json={"secrets": [secret]}, cookies=auth_user_cookie(other)).json()
    assert res == {"claimed": [], "awaiting_email_confirmation": 0}  # a different email never matches, even with the secret
    assert db_session.scalar(select(ExternalPendingInterest)).claimed_at is None


def test_the_email_match_ignores_case_and_spaces(client, db_session):
    client.post(CAPTURE, json=_body(email="  Visitor@Example.TEST "))
    user = _verified_user(db_session, email=EMAIL, verified=True)
    assert len(client.post(CLAIM, json={"secrets": []}, cookies=auth_user_cookie(user)).json()["claimed"]) == 1


def test_an_expired_interest_is_not_linked_and_is_purged(client, db_session):
    secret = client.post(CAPTURE, json=_body()).json()["secret"]
    row = db_session.scalar(select(ExternalPendingInterest))
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.flush()
    user = _verified_user(db_session, verified=True)
    assert client.post(CLAIM, json={"secrets": [secret]}, cookies=auth_user_cookie(user)).json()["claimed"] == []
    client.post(CAPTURE, json=_body(2))  # a new capture clears the expired one
    assert db_session.query(ExternalPendingInterest).count() == 1


def test_several_rooms_are_linked_newest_first(client, db_session):
    s1 = client.post(CAPTURE, json=_body(1)).json()["secret"]
    s2 = client.post(CAPTURE, json=_body(2)).json()["secret"]
    user = _verified_user(db_session, verified=False)
    res = client.post(CLAIM, json={"secrets": [s1, s2]}, cookies=auth_user_cookie(user)).json()
    assert len(res["claimed"]) == 2
    ids = [c["opportunity_id"] for c in res["claimed"]]
    assert db_session.get(ExternalOpportunity, ids[0]).dedupe_hash == _cand(2).dedupe_hash  # most recent first


def test_claiming_needs_a_signed_in_user(client):
    assert client.post(CLAIM, json={"secrets": ["x"]}).status_code == 401


def test_a_room_that_has_gone_does_not_block_the_others(client, db_session):
    s1 = client.post(CAPTURE, json=_body(1)).json()["secret"]
    s2 = client.post(CAPTURE, json=_body(2)).json()["secret"]
    bad = db_session.scalars(select(ExternalPendingInterest).order_by(ExternalPendingInterest.id)).first()
    bad.payload_encrypted = "not-a-real-token"
    db_session.flush()
    user = _verified_user(db_session, verified=False)
    res = client.post(CLAIM, json={"secrets": [s1, s2]}, cookies=auth_user_cookie(user)).json()
    assert len(res["claimed"]) == 1


def test_phone_is_normalised():
    assert interest.normalise_phone("+44 (7700) 900-123") == "+447700900123"
    assert interest.normalise_phone("07700 900123") == "07700900123"
    with pytest.raises(interest.InterestRejected):
        interest.normalise_phone("123")
