"""After Zoiko Rooms invites a provider, the customers who were interested in that room hear what happens: the provider
replied, the provider started a listing, and the listing is live. One notice per customer per moment, in the app and by
email, with nothing about the provider. No real email is ever sent."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.external_search import ExternalListingInvitation
from app.models.listing import Listing
from app.models.notification import Notification
from app.models.party import Party
from app.schemas.external_search import ExternalCard
from app.services import external_interest_watch as watch
from app.services import external_listing_invitation as invites
from app.services import external_owner_lookup as owners
from app.services.external_providers import ExternalCandidate
from app.services.source_rights_registry import registry
from app.services.website_card_claim import claim_sealed

from tests.conftest import _make_user, auth_user_cookie

pytestmark = pytest.mark.usefixtures("external_activated")

RESPOND = "/api/public/listing-invitations/respond"
CLAIM = "/api/users/listing-invitations/claim"
VIEW = "/api/public/listing-invitations/view"


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    registry._cache = {"rentcast": {"source_id": "rentcast", "tier": "ACTIVE", "is_active": True, "allow_direct_contact": True,
                                    "outreach_channels": ["EMAIL"], "contact_extraction_permitted": True,
                                    "acquisition_mode": "LICENSED_API"}}
    monkeypatch.setattr(settings, "jwt_secret", "x" * 40)
    sent: list = []
    monkeypatch.setattr("app.core.mailer.send_email", lambda to, subject, **k: sent.append((to, subject, k)) or True)
    _setup.sent = sent  # type: ignore[attr-defined]
    yield
    registry._cache = None


def _cand(i=1):
    return ExternalCandidate(source_id="rentcast", external_id=f"L{i}", city="Palmer", region="AK", country="US",
                             room_type="Apartment", bedrooms=3, bathrooms=1, square_feet=900, year_built=1999, days_on_market=12,
                             advertised_price_minor=189500, currency="USD", price_period="MONTH",
                             exact_address="4116 High St, Unit 4112, Palmer, MA", provider_name="Agent",
                             provider_contact="agent@example.test", provider_contact_kind="LISTING_AGENT")


def _card():
    return ExternalCard(source_id="rentcast", source_tier="B", title="t", location_city="Palmer", location_region="AK",
                        location_country="US", rent_monthly=1895, currency="USD", room_type="Apartment")


def _interested(db, email, i=1):
    user = _make_user(db, email=email)
    opp = claim_sealed(db, user, trace_id="t", card=_card(), cand=_cand(i), shared_opp_id=None)
    db.flush()
    return user, opp


def _invitation(db, opp):
    row = ExternalListingInvitation(
        source_id="rentcast", external_id=owners.room_key(opp.dedupe_hash, f"opp:{opp.id}"), contact_hash="h" * 20, status="SENT",
        template_version="v1", area="Palmer, MA", room_type="Apartment", rent_text="USD 1,895 / month",
        sender_entity="Zoiko Realty Group Inc.", privacy_url="https://x.test/privacy", sent_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()
    return row, invites.make_token(row.id)


def _host(db, email="host@example.test"):
    user = _make_user(db, email=email)
    party = Party(party_type="host", status="active", jurisdiction="US")
    db.add(party)
    db.flush()
    user.party_id = party.id
    db.flush()
    return user


def _notices(db, user):
    return list(db.scalars(select(Notification).where(Notification.recipient_user_id == user.id,
                                                      Notification.notification_type == "external_search.update")))


def test_the_provider_replying_tells_every_interested_customer_once(client, db_session):
    a, opp = _interested(db_session, "a@example.test", i=1)
    b, _ = _interested(db_session, "b@example.test", i=1)  # a second customer asking about the same room
    other, _ = _interested(db_session, "other@example.test", i=2)  # a different room
    row, token = _invitation(db_session, opp)
    db_session.commit()

    r = client.post(RESPOND, json={"token": token})
    assert r.status_code == 200, r.text
    assert r.json()["responded"] is True
    assert len(_notices(db_session, a)) == 1 and len(_notices(db_session, b)) == 1
    assert _notices(db_session, other) == []
    assert {to for to, *_ in _setup.sent} == {"a@example.test", "b@example.test"}  # type: ignore[attr-defined]
    text = " ".join(n.message for n in _notices(db_session, a))
    assert "Palmer, MA" in text and "agent@example.test" not in text and "Agent" not in text  # nothing about the provider

    client.post(RESPOND, json={"token": token})  # a second click
    assert len(_notices(db_session, a)) == 1 and len(_setup.sent) == 2  # type: ignore[attr-defined]


def test_an_opted_out_provider_cannot_respond(client, db_session):
    a, opp = _interested(db_session, "a@example.test")
    row, token = _invitation(db_session, opp)
    row.opted_out_at = datetime.now(timezone.utc)
    db_session.commit()
    assert client.post(RESPOND, json={"token": token}).status_code == 409
    assert _notices(db_session, a) == []
    assert client.post(RESPOND, json={"token": "not-a-real-token-at-all"}).status_code == 400


def test_a_signed_in_provider_can_start_a_draft_listing_and_customers_are_told(client, db_session):
    a, opp = _interested(db_session, "a@example.test")
    row, token = _invitation(db_session, opp)
    host = _host(db_session)
    db_session.commit()

    assert client.post(CLAIM, json={"token": token}).status_code == 401  # needs an account
    r = client.post(CLAIM, json={"token": token}, cookies=auth_user_cookie(host))
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "DRAFT"  # nothing is published by claiming
    listing = db_session.get(Listing, r.json()["listing_id"])
    assert listing.party_id == host.party_id and listing.state == "DRAFT"
    db_session.refresh(row)
    assert row.listing_id == listing.id and row.responded_at is not None
    assert len(_notices(db_session, a)) == 1  # "being listed"
    assert client.get(VIEW, params={"token": token}).json()["claimed"] is True

    again = client.post(CLAIM, json={"token": token}, cookies=auth_user_cookie(host))
    assert again.status_code == 200 and again.json()["listing_id"] == listing.id  # the same draft, not a second one

    stranger = _host(db_session, "stranger@example.test")
    db_session.commit()
    taken = client.post(CLAIM, json={"token": token}, cookies=auth_user_cookie(stranger))
    assert taken.status_code == 409  # already claimed by someone else


def test_an_account_without_a_host_profile_cannot_claim(client, db_session):
    a, opp = _interested(db_session, "a@example.test")
    row, token = _invitation(db_session, opp)
    nobody = _make_user(db_session, email="nobody@example.test")
    db_session.commit()
    r = client.post(CLAIM, json={"token": token}, cookies=auth_user_cookie(nobody))
    assert r.status_code == 409 and "host profile" in r.json()["detail"]


def test_publishing_the_listing_tells_the_customers_it_is_live_once(client, db_session):
    a, opp = _interested(db_session, "a@example.test")
    b, _ = _interested(db_session, "b@example.test")
    row, token = _invitation(db_session, opp)
    host = _host(db_session)
    db_session.commit()
    listing = db_session.get(Listing, client.post(CLAIM, json={"token": token}, cookies=auth_user_cookie(host)).json()["listing_id"])
    before = len(_notices(db_session, a))

    listing.state = "PUBLISHED"
    told = watch.on_listing_live(db_session, listing)
    assert told == 2
    live = [n for n in _notices(db_session, a) if "now live" in n.title]
    assert len(live) == 1 and "Palmer" in live[0].message
    assert len(_notices(db_session, a)) == before + 1 and len(_notices(db_session, b)) == before + 1
    db_session.refresh(row)
    assert row.live_notified_at is not None

    assert watch.on_listing_live(db_session, listing) == 0  # told once, however often the listing is published again


def test_a_listing_not_started_from_an_invitation_notifies_nobody(db_session):
    a, opp = _interested(db_session, "a@example.test")
    host = _host(db_session)
    listing = Listing(id="Lxx1", slug="plain", name="Plain", property_type="private_room", room_type="x", city="Palmer",
                      location="x", price_per_night=1, currency="USD", rating=0.0, review_count=0, guests=1, bedrooms=1,
                      bathrooms=1, min_stay_nights=30, description="d", state="PUBLISHED", tags=[], party_id=host.party_id)
    db_session.add(listing)
    db_session.flush()
    assert watch.on_listing_live(db_session, listing) == 0
    assert _notices(db_session, a) == []


def test_a_failing_notice_never_stops_publishing(db_session, monkeypatch):
    a, opp = _interested(db_session, "a@example.test")
    row, _ = _invitation(db_session, opp)
    host = _host(db_session)
    listing = Listing(id="Lxx2", slug="p2", name="P2", property_type="private_room", room_type="x", city="Palmer", location="x",
                      price_per_night=1, currency="USD", rating=0.0, review_count=0, guests=1, bedrooms=1, bathrooms=1,
                      min_stay_nights=30, description="d", state="PUBLISHED", tags=[], party_id=host.party_id)
    db_session.add(listing)
    row.listing_id = listing.id
    db_session.flush()
    monkeypatch.setattr(watch, "_tell", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("mail down")))
    assert watch.on_listing_live(db_session, listing) == 0  # swallowed, not raised
