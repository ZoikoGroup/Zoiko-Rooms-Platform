"""The "list your room" invitation: every rule that must hold before it is sent, the email's content, and the
provider's own page and opt-out. (An admin sends it from an interested customer's request; that route is covered in
test_external_interests_admin.) No real email is ever sent."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.external_search import ExternalListingInvitation, ExternalMarketLegalPack, ProviderSuppression
from app.models.feature_flag import FeatureFlag
from app.services import external_listing_invitation as invites
from app.services import external_listing_store as store
from app.services.external_providers import ExternalCandidate
from app.services.provider_journey import contact_hash, make_provider_token
from app.services.source_rights_registry import registry

pytestmark = pytest.mark.usefixtures("external_activated")

ADDRESS = "3604 Cedar Springs Rd, Apt 417, Dallas, TX 75219"
VIEW = "/api/public/listing-invitations/view"
OPT_OUT = "/api/public/listing-invitations/opt-out"


def _rule(**kw):
    base = {"source_id": "rentcast", "tier": "ACTIVE", "is_active": True, "allow_direct_contact": True,
            "outreach_channels": ["EMAIL"], "contact_extraction_permitted": True, "acquisition_mode": "LICENSED_API"}
    base.update(kw)
    return base


@pytest.fixture(autouse=True)
def _setup(db_session, monkeypatch):
    registry._cache = {"rentcast": _rule()}
    monkeypatch.setattr(settings, "jwt_secret", "x" * 40)
    monkeypatch.setattr(settings, "external_listing_cache_days", 10)  # the suite default (0) would expire a room at once
    sent: list = []
    monkeypatch.setattr("app.core.mailer.send_email", lambda to, subject, **k: sent.append((to, subject, k)) or True)
    _setup.sent = sent  # type: ignore[attr-defined]
    yield
    registry._cache = None


def _room(db, contact="agent@example.com", country="US", external_id="L1", **kw):
    base = dict(
        source_id="rentcast", external_id=external_id, city="Dallas", region="TX", country=country, room_type="Apartment",
        bedrooms=1, advertised_price_minor=202000, currency="USD", price_period="MONTH", exact_address=ADDRESS,
        provider_name="Dana Agent", provider_contact=contact, provider_contact_kind="LISTING_OFFICE", bathrooms=1.0, square_feet=865, days_on_market=39,
    )
    base.update(kw)
    store.save(db, "rentcast", "Dallas", [ExternalCandidate(**base)])
    return invites.load_room(db, "rentcast", external_id)


def test_send_emails_one_invitation_records_it_and_refuses_a_repeat(db_session):
    room = _room(db_session)
    assert invites.eligibility(db_session, room).ok
    row = invites.send(db_session, room, admin_id=7)
    (to, subject, k), = _setup.sent  # type: ignore[attr-defined]
    assert to == "agent@example.com" and subject == invites.SUBJECT
    assert k["cta_url"].startswith(f"{settings.email_site_url}/provider/invite?token=")
    assert row.status == "SENT" and row.contact_hash == contact_hash("agent@example.com") and row.sent_by_admin_id == 7
    assert "agent@example.com" not in str(vars(row))  # only a hash is kept
    with pytest.raises(invites.InviteBlocked) as again:
        invites.send(db_session, room, admin_id=7)
    assert any("Already invited" in r for r in again.value.reasons)
    assert len(_setup.sent) == 1  # type: ignore[attr-defined]


def test_the_email_is_compliant_and_never_carries_the_address_or_owner(db_session):
    room = _room(db_session)
    invites.send(db_session, room, admin_id=1)
    (_, _, k), = _setup.sent  # type: ignore[attr-defined]
    text = " ".join([k["heading"], *k["body_lines"]]).lower()
    for banned in invites.FORBIDDEN_PHRASES:
        assert banned not in text
    assert "zoiko rooms, a trading name of" in text and "listing fee" in text
    assert "no rental commission" in text and "does not collect rent" in text
    assert "opt out" in text and "how we handle your information" in text and "licensed property listings service" in text
    assert "dallas, tx" in text and "usd 2,020" in text
    for private in ("cedar springs", "417", "mail st", "agent@example.com", "dana"):
        assert private not in text
    assert "provider/invite?token=" in text and "action=opt-out" in text


def test_preview_sends_nothing_and_explains_blocks(db_session):
    room = _room(db_session, contact=None)
    body = invites.preview(db_session, room)
    assert _setup.sent == []  # type: ignore[attr-defined]
    assert body["can_send"] is False and "No email address is stored for this room" in body["blocked_reasons"]
    assert body["to"] is None and body["template_version"] == invites.TEMPLATE_VERSION


@pytest.mark.parametrize("setup,reason", [
    ("no_email", "No email address is stored"),
    ("no_rule", "not active in the Source Rights Registry"),
    ("kill", "kill switch"),
    ("no_direct", "does not allow direct contact"),
    ("no_channel", "Email is not a permitted channel"),
    ("no_pack", "No approved Market Legal Pack"),
    ("flag_off", "outreach is switched off"),
    ("suppressed", "opted out"),
])
def test_every_rule_blocks_and_sends_nothing(db_session, setup, reason):
    room = _room(db_session, contact=None if setup == "no_email" else "agent@example.com", country="ZZ" if setup == "no_pack" else "US")
    if setup == "no_rule":
        registry._cache = {}
    elif setup == "kill":
        registry._cache = {"rentcast": _rule(kill_switch=True)}
    elif setup == "no_direct":
        registry._cache = {"rentcast": _rule(allow_direct_contact=False)}
    elif setup == "no_channel":
        registry._cache = {"rentcast": _rule(outreach_channels=["SMS"])}
    elif setup == "flag_off":
        db_session.execute(FeatureFlag.__table__.delete())
        db_session.add(FeatureFlag(name="external.provider_outreach", value=False, note="t", enabled_by="t"))
        db_session.flush()
    elif setup == "suppressed":
        db_session.add(ProviderSuppression(contact_hash=contact_hash("agent@example.com"), reason="OPT_OUT", created_by="t"))
        db_session.flush()
    elig = invites.eligibility(db_session, room)
    assert not elig.ok and any(reason.lower() in r.lower() for r in elig.reasons), elig.reasons
    with pytest.raises(invites.InviteBlocked):
        invites.send(db_session, room, admin_id=1)
    assert _setup.sent == []  # type: ignore[attr-defined]
    assert db_session.scalar(select(ExternalListingInvitation)) is None


def test_a_market_without_an_active_pack_cannot_be_invited_even_if_everything_else_is_fine(db_session):
    db_session.execute(ExternalMarketLegalPack.__table__.delete())
    room = _room(db_session)
    assert "No approved Market Legal Pack allows email outreach in US" in invites.eligibility(db_session, room).reasons


def test_a_failed_delivery_is_not_recorded_as_sent_and_can_be_retried(db_session, monkeypatch):
    room = _room(db_session)
    monkeypatch.setattr("app.core.mailer.send_email", lambda *a, **k: False)
    assert invites.send(db_session, room, admin_id=1).status == "FAILED"
    monkeypatch.setattr("app.core.mailer.send_email", lambda *a, **k: True)
    assert invites.send(db_session, room, admin_id=1).status == "SENT"  # a failed attempt does not block trying again


def _sent_token(db):
    invites.send(db, _room(db), admin_id=1)
    (_, _, k), = _setup.sent  # type: ignore[attr-defined]
    return k["cta_url"].split("token=")[1]


def test_the_provider_page_shows_only_non_identifying_words(client, db_session):
    token = _sent_token(db_session)
    body = client.get(VIEW, params={"token": token}).json()
    assert body["status"] == "ACTIVE" and body["area"] == "Dallas, TX" and body["room_type"] == "Apartment"
    assert body["rent_text"] == "USD 2,020 / month"
    assert "cedar" not in str(body).lower() and "agent@" not in str(body)


def test_opt_out_suppresses_the_contact_and_blocks_any_future_invite(client, db_session):
    token = _sent_token(db_session)
    res = client.post(OPT_OUT, json={"token": token})
    assert res.status_code == 200 and res.json()["status"] == "OPTED_OUT"
    assert db_session.scalar(select(ProviderSuppression).where(ProviderSuppression.contact_hash == contact_hash("agent@example.com")))
    assert client.post(OPT_OUT, json={"token": token}).status_code == 200  # safe to repeat
    other = _room(db_session, external_id="L2")  # the same contact, a different room
    elig = invites.eligibility(db_session, other)
    assert not elig.ok and any("opted out" in r for r in elig.reasons)


@pytest.mark.parametrize("bad", ["", "abc", "x.y", "a" * 50])
def test_forged_or_foreign_tokens_are_refused(client, bad):
    assert client.get(VIEW, params={"token": bad or "short"}).status_code == 400


def test_a_renter_outreach_token_is_not_a_listing_invite_token(client):
    assert client.get(VIEW, params={"token": make_provider_token(1)}).status_code == 400


def test_a_token_for_an_invitation_that_does_not_exist_is_refused(client):
    assert client.get(VIEW, params={"token": invites.make_token(999999)}).status_code == 400


def test_expired_token_is_refused():
    with pytest.raises(PermissionError):
        invites.read_token(invites.make_token(1, ttl_days=-1))


@pytest.mark.parametrize("entity", ["Zoiko Realty Group Inc.", "Zoiko Rooms Ltd"])
def test_a_company_name_never_gets_a_double_full_stop(db_session, entity):
    from app.models.external_search import ExternalMarketLegalPack

    for pack in db_session.scalars(select(ExternalMarketLegalPack)).all():
        pack.sender_legal_entity = entity
    db_session.flush()
    room = _room(db_session)
    inv, _ = invites.build_invitation(db_session, room, cta_url="https://x.test/i", opt_out_url="https://x.test/o")
    text = " ".join(inv.body_lines)
    assert ".." not in text
    assert f"a trading name of {entity.rstrip('.')}." in text  # exactly one full stop after the name
