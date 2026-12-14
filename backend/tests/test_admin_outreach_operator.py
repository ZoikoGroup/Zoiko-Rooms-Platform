"""Operator side of provider outreach: richer queue, audited contact view, send invitation now."""

from __future__ import annotations

import pytest

from app.models.external_search import ProviderOutreach
from app.models.party import Party
from app.models.user_account import UserAccount
from app.services.external_search_crypto import encrypt_optional
from app.services.source_rights_registry import registry

from tests.conftest import _make_admin, _make_user, auth_admin_cookie, auth_user_cookie
from tests.test_external_search_rest import _rule, _seed_opportunity

pytestmark = pytest.mark.usefixtures("external_activated")

BASE = "/api/admin/external-search/outreach"


@pytest.fixture(autouse=True)
def _reset_registry_cache():
    registry._cache = None
    yield
    registry._cache = None


def _pending(db, *, contact: str | None, channel: str = "EMAIL"):
    user = _make_user(db)
    opp = _seed_opportunity(db, source_id="s1")
    opp.provider_name = "Dana Agent"
    opp.provider_contact_encrypted = encrypt_optional(contact)
    opp.contact_kind = "LISTING_OFFICE"
    opp.exact_address_encrypted = encrypt_optional("1 Private Rd")
    po = ProviderOutreach(
        opportunity_id=opp.id, requested_by_user_id=user.id, channel=channel, outreach_status="PENDING"
    )
    db.add(po)
    db.flush()
    rule = _rule("s1", contact=True)
    rule["outreach_channels"] = ["EMAIL"]
    registry._cache = {"s1": rule}
    return po


def test_queue_shows_room_summary_but_no_contact(client, db_session):
    admin = _make_admin(db_session)
    _pending(db_session, contact="agent@example.com")
    row = client.get(BASE, cookies=auth_admin_cookie(admin)).json()[0]
    assert row["room_type"] == "PRIVATE_ROOM"
    assert row["advertised_price_minor"] == 85000
    assert row["contact_available"] is True
    assert "agent@example.com" not in str(row)


def test_detail_returns_contact_and_is_admin_only(client, db_session):
    admin = _make_admin(db_session)
    po = _pending(db_session, contact="agent@example.com")
    assert client.get(f"{BASE}/{po.id}").status_code == 401
    assert client.get(f"{BASE}/{po.id}", cookies=auth_user_cookie(db_session.get(UserAccount, po.requested_by_user_id))).status_code == 401
    res = client.get(f"{BASE}/{po.id}", cookies=auth_admin_cookie(admin))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["provider_contact"] == "agent@example.com"
    assert body["exact_address"] == "1 Private Rd"
    assert client.get(f"{BASE}/999999", cookies=auth_admin_cookie(admin)).status_code == 404


def test_send_emails_invitation_and_marks_sent(client, db_session, monkeypatch):
    admin = _make_admin(db_session)
    po = _pending(db_session, contact="agent@example.com")
    sent = []
    monkeypatch.setattr("app.core.mailer.send_email", lambda to, *a, **k: sent.append(to) or True)
    res = client.post(f"{BASE}/{po.id}/send", json={}, cookies=auth_admin_cookie(admin))
    assert res.status_code == 200, res.text
    assert res.json()["outreach_status"] == "SENT"
    assert sent == ["agent@example.com"]
    # Sending twice is refused.
    assert client.post(f"{BASE}/{po.id}/send", json={}, cookies=auth_admin_cookie(admin)).status_code == 409


def test_send_without_contact_needs_an_email(client, db_session, monkeypatch):
    admin = _make_admin(db_session)
    po = _pending(db_session, contact=None)
    sent = []
    monkeypatch.setattr("app.core.mailer.send_email", lambda to, *a, **k: sent.append(to) or True)
    assert client.post(f"{BASE}/{po.id}/send", json={}, cookies=auth_admin_cookie(admin)).status_code == 409
    res = client.post(
        f"{BASE}/{po.id}/send", json={"contact_email": "found@example.com"}, cookies=auth_admin_cookie(admin)
    )
    assert res.status_code == 200, res.text
    assert sent == ["found@example.com"]


def test_send_rejects_bad_email(client, db_session):
    admin = _make_admin(db_session)
    po = _pending(db_session, contact=None)
    res = client.post(f"{BASE}/{po.id}/send", json={"contact_email": "nope"}, cookies=auth_admin_cookie(admin))
    assert res.status_code == 422


def test_whole_flow_interest_to_invitation_to_listing(client, db_session, monkeypatch):
    """Renter shows interest -> admin sees the owner details and sends the invitation -> the owner accepts
    and claims the room -> a DRAFT listing owned by them exists, linked to the original lead."""
    from app.models.listing import Listing
    from app.services.provider_journey import provider_links

    admin = _make_admin(db_session)
    renter = _make_user(db_session)
    opp = _seed_opportunity(db_session, source_id="s1")
    opp.discovered_by_user_id = renter.id
    opp.provider_name = "Dana Agent"
    opp.provider_contact_encrypted = encrypt_optional("agent@example.com")
    opp.contact_kind = "LISTING_OFFICE"
    rule = _rule("s1", contact=True)
    rule["outreach_channels"] = ["EMAIL"]
    registry._cache = {"s1": rule}
    sent = []
    monkeypatch.setattr("app.core.mailer.send_email", lambda to, *a, **k: sent.append((to, k.get("cta_url"))) or True)

    # 1. The renter shows interest.
    res = client.post(
        f"/api/users/external-search/opportunities/{opp.id}/contact",
        json={"message": "I am interested", "consent_fields": ["desired_area"]},
        cookies=auth_user_cookie(renter),
    )
    assert res.status_code == 200, res.text
    outreach_id = res.json()["outreach_id"]

    # 2. Admin sees the request and the owner's details.
    queue = client.get(BASE, cookies=auth_admin_cookie(admin)).json()
    assert [r["outreach_id"] for r in queue] == [outreach_id]
    detail = client.get(f"{BASE}/{outreach_id}", cookies=auth_admin_cookie(admin)).json()
    assert detail["provider_contact"] == "agent@example.com"

    # 3. Admin sends the invitation; the owner gets a link without the renter's identity.
    assert client.post(f"{BASE}/{outreach_id}/send", json={}, cookies=auth_admin_cookie(admin)).json()["outreach_status"] == "SENT"
    assert sent[0][0] == "agent@example.com"
    invite = provider_links(outreach_id)["respond_url"].split("token=")[-1]
    token = client.post("/api/public/provider/exchange", json={"token": invite}).json()["session_token"]

    # 4. The owner accepts on the portal (no account needed) and the renter is told.
    res = client.post(
        "/api/public/provider/respond",
        json={"token": token, "decision": "ACCEPT", "model": "CLAIM_AND_LIST", "accepted_terms": True,
              "provider_name": "Dana Agent"},
    )
    assert res.status_code == 200, res.text

    # 5. The owner signs in and claims the room: a DRAFT listing they own, linked to the lead.
    host = _make_user(db_session, email="host@test.com")
    host_party = Party(party_type="host", status="active", jurisdiction="US")
    db_session.add(host_party)
    db_session.flush()
    host.party_id = host_party.id
    db_session.flush()
    res = client.post("/api/users/external-search/claim", json={"token": token}, cookies=auth_user_cookie(host))
    assert res.status_code == 200, res.text
    listing = db_session.get(Listing, res.json()["listing_id"])
    assert listing.state == "DRAFT" and listing.party_id == host.party_id
    db_session.refresh(opp)
    assert opp.internal_listing_id == listing.id
