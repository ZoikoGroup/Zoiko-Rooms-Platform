"""Hosts can archive a property (QA BUG-038): it leaves the active list and only its owner may do it."""

from __future__ import annotations

from app.models.party import Party
from app.models.property import Property
from tests.conftest import _make_user, auth_user_cookie


def _host(db, email):
    party = Party(party_type="provider", status="active", jurisdiction="England")
    db.add(party)
    db.flush()
    user = _make_user(db, email=email)
    user.party_id = party.id
    db.commit()
    return user


def _property(db, host):
    prop = Property(owner_party_id=host.party_id, address="1 Archive Rd", city="London", jurisdiction_code="England")
    db.add(prop)
    db.commit()
    return prop


def test_owner_archives_property(client, db_session):
    host = _host(db_session, "archive-host@test.com")
    prop = _property(db_session, host)
    r = client.post(f"/api/users/hosting/properties/{prop.id}/archive", cookies=auth_user_cookie(host))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "archived"
    listed = client.get("/api/users/hosting/properties", cookies=auth_user_cookie(host)).json()
    assert [p["status"] for p in listed] == ["archived"]
    again = client.post(f"/api/users/hosting/properties/{prop.id}/archive", cookies=auth_user_cookie(host))
    assert again.status_code == 200


def test_other_host_cannot_archive(client, db_session):
    owner = _host(db_session, "archive-owner@test.com")
    other = _host(db_session, "archive-other@test.com")
    prop = _property(db_session, owner)
    r = client.post(f"/api/users/hosting/properties/{prop.id}/archive", cookies=auth_user_cookie(other))
    assert r.status_code == 403
