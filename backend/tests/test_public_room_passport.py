"""Public Room Passport (app screen 7): the three publication checks with dates and the
kinds of evidence, for publicly listed rooms only, and never any evidence details."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.models.listing import Listing
from tests.conftest import make_room_publishable
from tests.test_self_listing_restriction import _make_host_and_listing


def _public_room(db: Session, email: str) -> str:
    """A published listing whose room passes all three publication checks."""
    _host, listing_id = _make_host_and_listing(db, email=email)
    make_room_publishable(db, db.get(Listing, listing_id).room)
    return listing_id


def _passport(client, listing_id: str):
    return client.get(f"/api/public/listings/{listing_id}/passport")


def test_a_public_room_shows_all_three_checks_and_the_evidence_kinds(client, db_session: Session):
    listing_id = _public_room(db_session, "pp-host1@test.com")
    res = _passport(client, listing_id)
    assert res.status_code == 200
    body = res.json()
    assert body["listingId"] == listing_id
    assert [c["key"] for c in body["checks"]] == ["identity", "property", "authority"]
    assert all(c["verified"] for c in body["checks"])
    keys = {e["key"] for e in body["evidence"]}
    assert "provider_declared" in keys
    assert "address_checked" in keys


def test_it_never_exposes_evidence_details(client, db_session: Session):
    listing_id = _public_room(db_session, "pp-host2@test.com")
    text = json.dumps(_passport(client, listing_id).json()).lower()
    for leak in ("pp-host2", "@test.com", "document_file", "evidence_ref", "principal", "notes", "address\":"):
        assert leak not in text


def test_a_room_that_is_not_public_has_no_passport(client, db_session: Session):
    _host, listing_id = _make_host_and_listing(db_session, email="pp-host3@test.com")
    listing = db_session.get(Listing, listing_id)
    listing.state = "PAUSED"
    db_session.commit()
    assert _passport(client, listing_id).status_code == 404
    assert _passport(client, "L-DOES-NOT-EXIST").status_code == 404
