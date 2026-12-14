"""Admin view of customers interested in an external room: the customer, the room, the owner (looked up when the
admin opens the entry) and the invitation to the owner by email or letter. No real request or email is ever made."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.admin_user import AdminUser
from app.models.external_search import (
    ExternalListingInvitation, ExternalMarketLegalPack, ExternalOpportunity, ProviderOutreach, ProviderSuppression,
)
from app.schemas.external_search import ExternalCard
from app.services import external_interest as interest
from app.services import external_interest_admin as svc
from app.services import website_card_handle as wch
from app.services.external_providers import ExternalCandidate
from app.services.source_rights_registry import registry
from app.services.website_card_claim import claim_sealed

from tests.conftest import _make_admin, _make_user, auth_admin_cookie

pytestmark = pytest.mark.usefixtures("external_activated")

BASE = "/api/admin/external-interests"
HOUSE = "5500 Grand Lake Dr, San Antonio, TX 78244"
OWNER_RECORD = {
    "formattedAddress": HOUSE, "zipCode": "78244", "ownerOccupied": False,
    "owner": {"names": ["Pat Example"], "type": "Individual", "mailingAddress": {"formattedAddress": "9 Mail St, Austin, TX 78701"}},
}


def _rule(**kw):
    base = {"source_id": "rentcast", "tier": "ACTIVE", "is_active": True, "allow_direct_contact": True,
            "outreach_channels": ["EMAIL"], "contact_extraction_permitted": True, "acquisition_mode": "LICENSED_API"}
    base.update(kw)
    return base


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    registry._cache = {"rentcast": _rule()}
    monkeypatch.setattr(settings, "jwt_secret", "x" * 40)
    monkeypatch.setattr(settings, "rentcast_owner_lookup_enabled", True)
    monkeypatch.setattr(settings, "rentcast_api_key", "test-key")
    monkeypatch.setattr(settings, "external_interest_ttl_days", 7)
    monkeypatch.setattr(settings, "external_interest_rate_limit_max", 100)
    real_client = httpx.Client
    api = SimpleNamespace(calls=[], body=[OWNER_RECORD])

    def handler(request):
        api.calls.append(request)
        return httpx.Response(200, json=api.body)

    monkeypatch.setattr("app.services.external_owner_lookup.httpx.Client",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    sent: list = []
    monkeypatch.setattr("app.core.mailer.send_email", lambda to, subject, **k: sent.append((to, subject, k)) or True)
    _setup.api, _setup.sent = api, sent  # type: ignore[attr-defined]
    yield
    registry._cache = None


def _cand(i=1, contact=None, **kw):
    base = dict(source_id="rentcast", external_id=f"L{i}", city="Dallas", region="TX", country="US", room_type="Apartment",
                bedrooms=2, bathrooms=1.5, square_feet=900, year_built=1999, days_on_market=12, advertised_price_minor=202000,
                currency="USD", price_period="MONTH", exact_address=HOUSE, provider_name="Dana Agent", provider_contact=contact, provider_contact_kind="LISTING_OFFICE")
    base.update(kw)
    return ExternalCandidate(**base)


def _card():
    return ExternalCard(source_id="rentcast", source_tier="B", title="t", location_city="Dallas", location_region="TX",
                        location_country="US", rent_monthly=2020, currency="USD", room_type="Apartment")


def _signed_up(db, email="buyer@example.test", name="Bea Buyer", i=1, contact=None, requested=False):
    user = _make_user(db, email=email)
    user.full_name, user.phone = name, "+1 2125551234"
    db.flush()
    opp = claim_sealed(db, user, trace_id="t", card=_card(), cand=_cand(i, contact), shared_opp_id=None)
    if requested:
        db.add(ProviderOutreach(opportunity_id=opp.id, requested_by_user_id=user.id, channel="EMAIL", outreach_status="PENDING",
                                consent_record={"message": "Please connect us", "consent_fields": ["desired_area"],
                                                "lead_details": {"desired_area": "Dallas"}}))
    db.flush()
    return user, opp


def _pending(db, email="lead@example.test", i=9, contact=None):
    handle = wch.seal(_card(), _cand(i, contact))
    return interest.capture(db, handle=handle, email=email, phone="+1 2125559876")


def _ck(db):
    existing = db.scalar(select(AdminUser).where(AdminUser.email == "admin@test.com"))
    return auth_admin_cookie(existing or _make_admin(db))


def test_admin_only(client, db_session):
    assert client.get(BASE).status_code == 401
    assert client.post(f"{BASE}/opp-1/owner-lookup", json={"confirm": True}).status_code == 401


def test_the_list_shows_each_stage_with_the_customer_and_the_room(client, db_session):
    _signed_up(db_session, "a@example.test", "Ann Asker", i=1)
    _signed_up(db_session, "b@example.test", "Bob Booker", i=2, requested=True)
    _pending(db_session, "lead@example.test", i=3)
    body = client.get(BASE, cookies=_ck(db_session)).json()
    stages = {i["customer"]["email"]: i for i in body["interests"]}
    assert set(i["stage"] for i in body["interests"]) == {"SIGNED_UP", "REQUESTED", "WAITING_SIGNUP"}
    asker, booker, lead = stages["a@example.test"], stages["b@example.test"], stages["lead@example.test"]
    assert asker["customer"]["name"] == "Ann Asker" and asker["customer"]["phone"] == "+1 2125551234"
    assert booker["stage"] == "REQUESTED" and booker["outreach_status"] == "PENDING"
    assert booker["consent"]["message"] == "Please connect us" and booker["consent"]["lead_details"] == {"desired_area": "Dallas"}
    assert lead["customer"]["phone"] == "+12125559876" and lead["customer"]["name"] is None
    room = asker["room"]
    assert room["exact_address"] == HOUSE and room["provider_name"] == "Dana Agent" and room["bedrooms"] == 2
    assert room["bathrooms"] == 1.5 and room["square_feet"] == 900 and room["advertised_price_minor"] == 202000
    assert lead["room"]["exact_address"] == HOUSE and lead["room"]["bedrooms"] == 2
    assert body["owner_lookup"] == {"enabled": True, "used": body["owner_lookup"]["used"], "cap": settings.rentcast_monthly_request_cap}


def test_a_linked_room_keeps_its_facts_after_the_search_expires(db_session):
    _, opp = _signed_up(db_session)
    assert opp.source_listing_id == "L1"
    assert opp.raw_data["bedrooms"] == 2 and opp.raw_data["square_feet"] == 900 and opp.raw_data["year_built"] == 1999


def test_opening_an_entry_looks_the_owner_up_once_and_keeps_it(client, db_session):
    _, opp = _signed_up(db_session)
    ck = _ck(db_session)
    key = f"opp-{opp.id}"
    assert client.post(f"{BASE}/{key}/owner-lookup", json={}, cookies=ck).status_code == 400  # needs the confirm marker
    res = client.post(f"{BASE}/{key}/owner-lookup", json={"confirm": True}, cookies=ck).json()
    assert res["status"] == "FOUND" and res["request_made"] is True and len(_setup.api.calls) == 1  # type: ignore[attr-defined]
    assert res["owner"]["owner"]["names"] == ["Pat Example"] and res["owner"]["owner"]["owner_occupied"] is False
    again = client.post(f"{BASE}/{key}/owner-lookup", json={"confirm": True}, cookies=ck).json()
    assert again["status"] == "CACHED_FOUND" and again["request_made"] is False and len(_setup.api.calls) == 1  # type: ignore[attr-defined]
    listed = next(i for i in client.get(BASE, cookies=ck).json()["interests"] if i["key"] == key)
    assert listed["owner"]["checked"] is True and listed["owner"]["owner"]["mailing_address"] == "9 Mail St, Austin, TX 78701"


def test_two_customers_for_the_same_room_share_one_owner_lookup(client, db_session):
    _, first = _signed_up(db_session, "one@example.test", i=1)
    _, second = _signed_up(db_session, "two@example.test", i=1)
    ck = _ck(db_session)
    client.post(f"{BASE}/opp-{first.id}/owner-lookup", json={"confirm": True}, cookies=ck)
    res = client.post(f"{BASE}/opp-{second.id}/owner-lookup", json={"confirm": True}, cookies=ck).json()
    assert res["status"] == "CACHED_FOUND" and len(_setup.api.calls) == 1  # type: ignore[attr-defined]


def test_a_customer_who_has_not_signed_up_yet_can_have_the_owner_looked_up(client, db_session):
    _pending(db_session, i=4)
    from app.models.external_search import ExternalPendingInterest
    row = db_session.scalar(select(ExternalPendingInterest))
    res = client.post(f"{BASE}/pending-{row.id}/owner-lookup", json={"confirm": True}, cookies=_ck(db_session)).json()
    assert res["status"] == "FOUND" and res["owner"]["owner"]["names"] == ["Pat Example"]


def test_signing_up_later_does_not_cost_a_second_lookup(client, db_session):
    secret = _pending(db_session, "later@example.test", i=5).secret
    from app.models.external_search import ExternalPendingInterest
    row = db_session.scalar(select(ExternalPendingInterest))
    ck = _ck(db_session)
    assert client.post(f"{BASE}/pending-{row.id}/owner-lookup", json={"confirm": True}, cookies=ck).json()["status"] == "FOUND"
    user = _make_user(db_session, email="later@example.test")
    interest.claim_for_user(db_session, user, [secret])
    opp = db_session.scalar(select(ExternalOpportunity).where(ExternalOpportunity.discovered_by_user_id == user.id))
    res = client.post(f"{BASE}/opp-{opp.id}/owner-lookup", json={"confirm": True}, cookies=ck).json()
    assert res["status"] == "CACHED_FOUND" and len(_setup.api.calls) == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize("setup,status_", [("off", "DISABLED"), ("nokey", "NOT_CONFIGURED"), ("norule", "NOT_ALLOWED"), ("other", "NOT_ALLOWED")])
def test_the_owner_lookup_answers_plainly_when_it_cannot_run(client, db_session, monkeypatch, setup, status_):
    _, opp = _signed_up(db_session)
    if setup == "off":
        monkeypatch.setattr(settings, "rentcast_owner_lookup_enabled", False)
    elif setup == "nokey":
        monkeypatch.setattr(settings, "rentcast_api_key", "")
    elif setup == "norule":
        registry._cache = {}
    elif setup == "other":
        opp.source_id = "domain_au"
        db_session.flush()
    res = client.post(f"{BASE}/opp-{opp.id}/owner-lookup", json={"confirm": True}, cookies=_ck(db_session))
    assert res.status_code == 200 and res.json()["status"] == status_ and res.json()["request_made"] is False
    assert _setup.api.calls == []  # type: ignore[attr-defined]


def test_unknown_entries_are_404(client, db_session):
    ck = _ck(db_session)
    for key in ("opp-999", "pending-999", "nonsense", "opp-x"):
        assert client.post(f"{BASE}/{key}/owner-lookup", json={"confirm": True}, cookies=ck).status_code == 404


# -- the invitation to the owner ---------------------------------------------------------------------

def test_an_email_invitation_goes_only_to_a_contact_the_source_gave(client, db_session):
    _, with_contact = _signed_up(db_session, "x@example.test", i=1, contact="agent@example.com")
    _, without = _signed_up(db_session, "y@example.test", i=2, contact=None)
    ck = _ck(db_session)
    assert client.post(f"{BASE}/opp-{without.id}/invite", json={"confirm": True}, cookies=ck).status_code == 409
    assert client.post(f"{BASE}/opp-{with_contact.id}/invite", json={}, cookies=ck).status_code == 400
    ok = client.post(f"{BASE}/opp-{with_contact.id}/invite", json={"confirm": True}, cookies=ck)
    assert ok.status_code == 200, ok.text
    (to, _, k), = _setup.sent  # type: ignore[attr-defined]
    assert to == "agent@example.com" and "provider/invite?token=" in k["cta_url"]
    assert HOUSE.lower() not in " ".join(k["body_lines"]).lower()  # the address never goes in the email
    assert client.post(f"{BASE}/opp-{with_contact.id}/invite", json={"confirm": True}, cookies=ck).status_code == 409


def test_the_admin_can_correct_the_address_for_a_customer_who_has_not_signed_up(client, db_session):
    _pending(db_session, "lead@example.test", i=6, contact="agent@example.com")
    from app.models.external_search import ExternalPendingInterest
    row = db_session.scalar(select(ExternalPendingInterest))
    before = row.expires_at
    ck = _ck(db_session)
    key = f"pending-{row.id}"
    shown = [i for i in client.get(BASE, cookies=ck).json()["interests"] if i["key"] == key][0]
    assert shown["email_invite"]["to"] == "agent@example.com"
    assert client.put(f"{BASE}/{key}/provider-email", json={"email": "not an email"}, cookies=ck).status_code == 400
    ok = client.put(f"{BASE}/{key}/provider-email", json={"email": " me@mine.example "}, cookies=ck)
    assert ok.status_code == 200, ok.text
    assert ok.json()["view"]["email_invite"]["to"] == "me@mine.example"
    db_session.refresh(row)
    assert row.expires_at == before  # the 7-day limit on the saved details is not extended
    sent = client.post(f"{BASE}/{key}/invite", json={"confirm": True}, cookies=ck)
    assert sent.status_code == 200, sent.text
    (to, _, _k), = _setup.sent  # type: ignore[attr-defined]
    assert to == "me@mine.example"  # the corrected address, never the one the source gave
    assert client.put(f"{BASE}/pending-999/provider-email", json={"email": "a@b.example"}, cookies=ck).status_code == 404


def test_the_admin_can_correct_the_address_an_invitation_goes_to(client, db_session):
    _, opp = _signed_up(db_session, "x@example.test", i=1, contact="agent@example.com")
    _, pending = _pending(db_session, i=2), None
    ck = _ck(db_session)
    bad = client.put(f"{BASE}/opp-{opp.id}/provider-email", json={"email": "not an email"}, cookies=ck)
    assert bad.status_code == 400
    ok = client.put(f"{BASE}/opp-{opp.id}/provider-email", json={"email": " me@mine.example "}, cookies=ck)
    assert ok.status_code == 200, ok.text
    assert ok.json()["view"]["email_invite"]["to"] == "me@mine.example"
    sent = client.post(f"{BASE}/opp-{opp.id}/invite", json={"confirm": True}, cookies=ck)
    assert sent.status_code == 200, sent.text
    (to, _, _k), = _setup.sent  # type: ignore[attr-defined]
    assert to == "me@mine.example"  # the corrected address, never the one the source gave
    assert client.put(f"{BASE}/opp-999/provider-email", json={"email": "a@b.example"}, cookies=ck).status_code == 404
    assert client.put(f"{BASE}/opp-{opp.id}/provider-email", json={"email": "a@b.example"}).status_code == 401


def test_the_list_says_how_each_entry_can_be_invited(client, db_session):
    _, opp = _signed_up(db_session, i=1, contact="agent@example.com")
    item = client.get(BASE, cookies=_ck(db_session)).json()["interests"][0]
    assert item["email_invite"]["can_send"] is True and item["email_invite"]["to"] == "agent@example.com"
    assert item["letter"]["can_prepare"] is False
    assert any("POST" in r or "post" in r.lower() for r in item["letter"]["blocked_reasons"])
    assert "No owner is stored for this room yet" in item["letter"]["blocked_reasons"]


def _allow_post(db):
    registry._cache = {"rentcast": _rule(outreach_channels=["EMAIL", "POST"])}
    for pack in db.scalars(select(ExternalMarketLegalPack)).all():
        pack.permitted_outreach_channels = [*(pack.permitted_outreach_channels or []), "POST"]
    db.flush()


def test_a_letter_needs_the_post_channel_and_a_stored_owner(client, db_session):
    _, opp = _signed_up(db_session)
    ck = _ck(db_session)
    key = f"opp-{opp.id}"
    blocked = client.post(f"{BASE}/{key}/owner-letter", json={"confirm": True}, cookies=ck)
    assert blocked.status_code == 409 and "not a permitted channel" in blocked.json()["detail"]
    _allow_post(db_session)
    no_owner = client.post(f"{BASE}/{key}/owner-letter", json={"confirm": True}, cookies=ck)
    assert no_owner.status_code == 409 and "No owner is stored" in no_owner.json()["detail"]
    assert db_session.scalar(select(ExternalListingInvitation)) is None


def test_a_letter_is_addressed_to_the_owner_and_carries_their_own_link(client, db_session):
    _, opp = _signed_up(db_session)
    ck = _ck(db_session)
    key = f"opp-{opp.id}"
    client.post(f"{BASE}/{key}/owner-lookup", json={"confirm": True}, cookies=ck)
    _allow_post(db_session)
    preview = client.get(f"{BASE}/{key}/owner-letter-preview", cookies=ck).json()
    assert preview["can_prepare"] is True and preview["letter"]["addressee"][0] == "Pat Example"
    assert db_session.scalar(select(ExternalListingInvitation)) is None  # a preview records nothing
    assert client.post(f"{BASE}/{key}/owner-letter", json={}, cookies=ck).status_code == 400
    res = client.post(f"{BASE}/{key}/owner-letter", json={"confirm": True}, cookies=ck)
    assert res.status_code == 200, res.text
    letter = res.json()["letter"]
    assert letter["addressee"] == ["Pat Example", "9 Mail St", "Austin", "TX 78701"]
    assert letter["salutation"] == "Dear Pat Example," and "Zoiko Rooms, a trading name of" in " ".join(letter["body_lines"])
    text = " ".join(letter["body_lines"]).lower()
    for banned in ("partnered", "your listing is verified", "guaranteed"):
        assert banned not in text
    assert "listing fee" in text and "no rental commission" in text and "to opt out, visit:" in text
    assert HOUSE.lower() not in text and "5500" not in text  # no street address in the letter
    assert "provider/invite?token=" in letter["link_url"] and "action=opt-out" in letter["opt_out_url"]
    row = db_session.scalar(select(ExternalListingInvitation))
    assert row.status == "LETTER" and row.template_version == svc.LETTER_VERSION
    assert "Mail St" not in str(vars(row))  # the row keeps only a hash of the address
    again = client.post(f"{BASE}/{key}/owner-letter", json={"confirm": True}, cookies=ck)
    assert again.status_code == 409 and "already prepared" in again.json()["detail"]


def test_the_owner_can_opt_out_from_the_letter_link(client, db_session):
    _, first = _signed_up(db_session, "a@example.test", i=1)
    ck = _ck(db_session)
    client.post(f"{BASE}/opp-{first.id}/owner-lookup", json={"confirm": True}, cookies=ck)
    _allow_post(db_session)
    link = client.post(f"{BASE}/opp-{first.id}/owner-letter", json={"confirm": True}, cookies=ck).json()["letter"]["link_url"]
    token = link.split("token=")[1]
    res = client.post("/api/public/listing-invitations/opt-out", json={"token": token})
    assert res.status_code == 200 and res.json()["status"] == "OPTED_OUT"
    assert db_session.scalar(select(ProviderSuppression))
    # the same owner of another room (same mailing address) is now suppressed too
    _, second = _signed_up(db_session, "b@example.test", i=2)
    client.post(f"{BASE}/opp-{second.id}/owner-lookup", json={"confirm": True}, cookies=ck)
    blocked = client.post(f"{BASE}/opp-{second.id}/owner-letter", json={"confirm": True}, cookies=ck)
    assert blocked.status_code == 409 and "opted out" in blocked.json()["detail"]


def test_an_owner_record_without_a_mailing_address_cannot_be_written_to(client, db_session):
    _, opp = _signed_up(db_session)
    _setup.api.body = [{"formattedAddress": HOUSE, "zipCode": "78244", "owner": {"names": ["Pat Example"], "type": "Individual"}}]  # type: ignore[attr-defined]
    ck = _ck(db_session)
    client.post(f"{BASE}/opp-{opp.id}/owner-lookup", json={"confirm": True}, cookies=ck)
    _allow_post(db_session)
    res = client.post(f"{BASE}/opp-{opp.id}/owner-letter", json={"confirm": True}, cookies=ck)
    assert res.status_code == 409


# -- allowing a channel from the command line ---------------------------------------------------------

def test_allow_channel_permits_a_channel_for_the_source_and_the_market_only(db_session):
    from app.services import external_setup as setup

    setup.ensure_sources(db_session)
    row, pack = setup.allow_channel(db_session, "rentcast", "post", market="us", approved_by="test")
    assert "POST" in row.outreach_channels and "POST" in pack.permitted_outreach_channels
    assert "EMAIL" in pack.permitted_outreach_channels  # what was there is kept
    before = list(row.outreach_channels)
    setup.allow_channel(db_session, "rentcast", "POST", market="US", approved_by="test")
    assert row.outreach_channels == before  # saying it twice changes nothing
    with pytest.raises(ValueError):
        setup.allow_channel(db_session, "rentcast", "CARRIER_PIGEON", market="US", approved_by="test")
    with pytest.raises(ValueError):
        setup.allow_channel(db_session, "rentcast", "POST", market="ZZ", approved_by="test")
    with pytest.raises(ValueError):
        setup.allow_channel(db_session, "nope", "POST", market="US", approved_by="test")


# -- "cannot be reached": the customer is told, with ways forward ------------------------------------------------

def test_the_message_to_the_customer_is_read_first_and_never_names_the_advertiser_or_owner(client, db_session):
    _, opp = _signed_up(db_session, "buyer@example.test", i=1, contact=None)
    ck = _ck(db_session)
    client.post(f"{BASE}/opp-{opp.id}/owner-lookup", json={"confirm": True}, cookies=ck)  # an owner is on file too
    res = client.get(f"{BASE}/opp-{opp.id}/unreachable-preview", cookies=ck).json()
    assert _setup.sent == []  # type: ignore[attr-defined]  # reading is not sending
    assert res["can_send"] is True and res["to"] == "buyer@example.test"
    text = " ".join([res["heading"], *res["body_lines"]]).lower()
    assert "don't have contact details for the owner" in text and "nothing about you was shared" in text
    assert "stays on file" in text and "can't confirm that the room is still available" in text
    assert "dallas" in text and "$" not in text and "usd 2,020" in text
    for private in ("grand lake", "5500", "dana", "pat example", "mail st", "agent@"):
        assert private not in text
    assert res["cta_url"].endswith("/find-a-room?city=Dallas") and res["cta_label"] == "See rooms in Dallas"  # the bare city name


def test_marking_it_tells_the_customer_once_and_records_it(client, db_session):
    user, opp = _signed_up(db_session, "buyer@example.test", requested=True)
    ck = _ck(db_session)
    key = f"opp-{opp.id}"
    assert client.post(f"{BASE}/{key}/unreachable", json={}, cookies=ck).status_code == 400  # needs the confirm marker
    assert _setup.sent == []  # type: ignore[attr-defined]
    res = client.post(f"{BASE}/{key}/unreachable", json={"confirm": True}, cookies=ck)
    assert res.status_code == 200, res.text
    (to, subject, k), = _setup.sent  # type: ignore[attr-defined]
    assert to == "buyer@example.test" and "update on the room you asked about" in subject
    assert k["cta_url"].endswith("/find-a-room?city=Dallas")

    from app.models.external_search import ExternalInterestOutcome, ProviderOutreach
    outcome = db_session.scalar(select(ExternalInterestOutcome))
    assert outcome.outcome == "UNREACHABLE" and outcome.notify_status == "SENT" and outcome.notified_at is not None
    assert "buyer@example.test" not in str(vars(outcome))  # only a hash of the customer's email
    assert db_session.scalar(select(ProviderOutreach)).provider_response == "UNREACHABLE"  # their request page shows it

    from app.models.notification import Notification
    note = db_session.scalar(select(Notification).where(Notification.recipient_user_id == user.id))
    assert note is not None and "can't reach the owner" in note.title.lower()

    listed = next(i for i in client.get(BASE, cookies=ck).json()["interests"] if i["key"] == key)
    assert listed["outcome"]["status"] == "UNREACHABLE" and listed["outcome"]["notify_status"] == "SENT"
    again = client.post(f"{BASE}/{key}/unreachable", json={"confirm": True}, cookies=ck)
    assert again.status_code == 409 and "already told" in again.json()["detail"]
    assert len(_setup.sent) == 1  # type: ignore[attr-defined]  # the customer is never told twice


def test_a_customer_who_never_signed_up_is_told_and_their_details_are_wiped(client, db_session):
    _pending(db_session, "lead@example.test", i=4)
    from app.models.external_search import ExternalPendingInterest
    row = db_session.scalar(select(ExternalPendingInterest))
    ck = _ck(db_session)
    res = client.post(f"{BASE}/pending-{row.id}/unreachable", json={"confirm": True}, cookies=ck)
    assert res.status_code == 200, res.text
    (to, _, k), = _setup.sent  # type: ignore[attr-defined]
    assert to == "lead@example.test" and "no longer keep the email address and phone number" in " ".join(k["body_lines"])
    db_session.refresh(row)
    assert row.email_encrypted is None and row.phone_encrypted is None and row.payload_encrypted is None
    assert not any(i["key"] == f"pending-{row.id}" for i in client.get(BASE, cookies=ck).json()["interests"])


def test_a_room_that_was_invited_is_not_unreachable(client, db_session):
    _, opp = _signed_up(db_session, "buyer@example.test", contact="agent@example.com")
    ck = _ck(db_session)
    assert client.post(f"{BASE}/opp-{opp.id}/invite", json={"confirm": True}, cookies=ck).status_code == 200
    _setup.sent.clear()  # type: ignore[attr-defined]
    res = client.post(f"{BASE}/opp-{opp.id}/unreachable", json={"confirm": True}, cookies=ck)
    assert res.status_code == 409 and "invitation was already sent" in res.json()["detail"]
    assert _setup.sent == []  # type: ignore[attr-defined]


def test_a_failed_email_records_nothing_so_it_can_be_tried_again(client, db_session, monkeypatch):
    _, opp = _signed_up(db_session, "buyer@example.test")
    ck = _ck(db_session)
    monkeypatch.setattr("app.core.mailer.send_email", lambda *a, **k: False)
    res = client.post(f"{BASE}/opp-{opp.id}/unreachable", json={"confirm": True}, cookies=ck)
    assert res.status_code == 502
    from app.models.external_search import ExternalInterestOutcome
    assert db_session.scalar(select(ExternalInterestOutcome)) is None
    monkeypatch.setattr("app.core.mailer.send_email", lambda *a, **k: True)
    assert client.post(f"{BASE}/opp-{opp.id}/unreachable", json={"confirm": True}, cookies=ck).status_code == 200


def test_it_needs_an_admin_and_a_known_entry(client, db_session):
    assert client.get(f"{BASE}/opp-1/unreachable-preview").status_code == 401
    assert client.post(f"{BASE}/opp-1/unreachable", json={"confirm": True}).status_code == 401
    ck = _ck(db_session)
    assert client.post(f"{BASE}/opp-999/unreachable", json={"confirm": True}, cookies=ck).status_code == 404


def test_the_list_says_when_and_why_an_entry_cannot_be_marked(client, db_session):
    _, opp = _signed_up(db_session, "buyer@example.test", contact="agent@example.com")
    ck = _ck(db_session)
    item = client.get(BASE, cookies=ck).json()["interests"][0]
    assert item["outcome"] is None and item["unreachable_blocked_reasons"] == []
    client.post(f"{BASE}/opp-{opp.id}/invite", json={"confirm": True}, cookies=ck)
    item = client.get(BASE, cookies=ck).json()["interests"][0]
    assert any("invitation was already sent" in r for r in item["unreachable_blocked_reasons"])


def test_a_link_with_a_state_in_the_city_uses_the_bare_city_name():
    from app.services.external_interest_admin import _city_for_link

    def fake(city):
        return SimpleNamespace(room=SimpleNamespace(get=lambda k: city if k == "city" else None))

    assert _city_for_link(fake("Kingman AZ")) == "Kingman"
    assert _city_for_link(fake("Salt Lake City UT")) == "Salt Lake City"
    assert _city_for_link(fake("Kingman")) == "Kingman"
    assert _city_for_link(fake("")) == ""
