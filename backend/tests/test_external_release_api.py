"""E-sign callback + renter permission/release + provider redeem
(ZR-SEARCH-003 T23, T28-T33, T42; ZR-PARTNER-001 SS9)."""

from __future__ import annotations

import json
import time

import pytest

from app.models.external_release import (
    ExternalConversionCase, ProviderAgreement, RenterDisclosurePermission,
)
from app.models.external_search import ExternalOpportunity
from app.services import esign_webhook
from app.services.external_search_crypto import encrypt_optional
from app.services.source_rights_registry import registry
from tests.conftest import _make_user, auth_user_cookie

pytestmark = pytest.mark.usefixtures("external_activated")

WEBHOOK = "/api/public/external-release/webhooks/agreements"
BASE = "/api/users/external-release"
REDEEM = "/api/public/external-release/redeem"
SECRET = "test-esign-secret"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "esign_webhook_secret", SECRET)
    registry._cache = {"s1": {"source_id": "s1", "tier": "B", "allow_fallback": True, "is_active": True,
                              "masking_permitted": True, "permitted_fields": ["approx_location"]}}
    yield
    registry._cache = None


@pytest.fixture
def outbox(monkeypatch):
    """Captures the delivery email so a test can read the link the provider gets."""
    sent: list[dict] = []

    def fake_send(to, subject, **kw):
        sent.append({"to": to, "subject": subject, **kw})
        return True

    monkeypatch.setattr("app.services.release_delivery.send_email", fake_send)
    return sent


def _token(outbox) -> str:
    from urllib.parse import parse_qs, urlparse
    return parse_qs(urlparse(outbox[-1]["cta_url"]).query)["token"][0]


def _hdr(body: bytes, ts: int | None = None, secret: str = SECRET) -> dict:
    ts = ts or int(time.time())
    return {"x-zoiko-signature": f"t={ts},v1={esign_webhook.sign(secret, ts, body)}",
            "content-type": "application/json"}


@pytest.fixture
def world(db_session):
    user = _make_user(db_session, email="renter-api@example.test")
    opp = ExternalOpportunity(
        market_code="GB", external_opportunity_id="opp-api-1", source_id="s1", status="PROVIDER_ACCEPTED",
        verification_status="VERIFIED_AUTHORITY", discovered_by_user_id=user.id,
        provider_contact_encrypted=encrypt_optional("agent@acme.test"),
    )
    db_session.add(opp)
    db_session.flush()
    case = ExternalConversionCase(opportunity_id=opp.id, market_code="GB", state="TERMS_ACCEPTED")
    db_session.add(case)
    db_session.flush()
    agr = ProviderAgreement(case_id=case.id, provider_ref="prov-1", market_code="GB", terms_version="1",
                            status="DRAFT", envelope_ref="env-1")
    db_session.add(agr)
    db_session.flush()
    return db_session, user, case, agr


def _execute(client, world):
    body = json.dumps({"envelope_ref": "env-1", "status": "completed"}).encode()
    res = client.post(WEBHOOK, content=body, headers=_hdr(body))
    assert res.status_code == 200, res.text
    world[0].expire_all()


# --- webhook ----------------------------------------------------------------


def test_valid_signed_callback_executes_agreement(client, world):
    _execute(client, world)
    _, _, case, agr = world
    assert agr.status == "EXECUTED" and agr.signature_verified
    assert case.state == "AGREEMENT_EXECUTED"


def test_replayed_callback_is_idempotent(client, world):
    _execute(client, world)
    body = json.dumps({"envelope_ref": "env-1", "status": "completed"}).encode()
    res = client.post(WEBHOOK, content=body, headers=_hdr(body))
    assert res.status_code == 200 and res.json()["result"] == "duplicate"


@pytest.mark.parametrize("headers_fn,reason", [
    (lambda b: _hdr(b, secret="wrong"), "SIGNATURE_INVALID"),                      # forged
    (lambda b: _hdr(b, ts=int(time.time()) - 3600), "TIMESTAMP_OUT_OF_TOLERANCE"),  # replayed late
    (lambda b: {"content-type": "application/json"}, "SIGNATURE_MALFORMED"),
])
def test_forged_stale_or_unsigned_callbacks_rejected(client, world, headers_fn, reason):  # T23
    body = json.dumps({"envelope_ref": "env-1", "status": "completed"}).encode()
    res = client.post(WEBHOOK, content=body, headers=headers_fn(body))
    assert res.status_code == 400 and res.json()["detail"] == reason
    world[0].expire_all()
    assert world[3].status == "DRAFT" and not world[3].signature_verified


def test_unconfigured_secret_fails_closed(client, world, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "esign_webhook_secret", "")
    body = json.dumps({"envelope_ref": "env-1", "status": "completed"}).encode()
    res = client.post(WEBHOOK, content=body, headers=_hdr(body))
    assert res.status_code == 400 and res.json()["detail"] == "WEBHOOK_NOT_CONFIGURED"


def test_unknown_envelope_rejected(client, world):
    body = json.dumps({"envelope_ref": "nope", "status": "completed"}).encode()
    res = client.post(WEBHOOK, content=body, headers=_hdr(body))
    assert res.status_code == 400 and res.json()["detail"] == "UNKNOWN_ENVELOPE"


def test_declined_callback_closes_case(client, world):
    body = json.dumps({"envelope_ref": "env-1", "status": "declined"}).encode()
    assert client.post(WEBHOOK, content=body, headers=_hdr(body)).status_code == 200
    world[0].expire_all()
    assert world[2].state == "DECLINED" and world[3].status == "TERMINATED"


# --- renter permission -> release -> redeem ---------------------------------


def _ready_case(client, world):
    """Executed agreement and a verified provider: the point permission is asked."""
    _execute(client, world)
    case = world[2]
    for s in ("VERIFICATION_PENDING", "PROVIDER_VERIFIED"):
        case.state = s
    world[0].flush()


def _grant(client, world, fields=("name", "email")):
    return client.post(f"{BASE}/cases/{world[2].id}/permissions", cookies=auth_user_cookie(world[1]),
                       json={"provider_ref": "prov-1", "field_set": list(fields)})


def test_full_flow_discloses_only_permitted_fields_once(client, world, outbox):
    _ready_case(client, world)
    res = _grant(client, world)
    assert res.status_code == 201 and res.json()["case_state"] == "INTRODUCTION_AUTHORIZED"
    rel = client.post(f"{BASE}/cases/{world[2].id}/release", headers={"Idempotency-Key": "idem-key-0001"}, cookies=auth_user_cookie(world[1]),
                      json={"permission_id": res.json()["permission_id"], "agreement_id": world[3].id,
                            "fields": ["name"]})
    assert rel.status_code == 200, rel.text
    assert "token" not in rel.json() and rel.json()["delivered_to"] == "provider"  # never back to the renter
    assert outbox[-1]["to"] == "agent@acme.test"
    token = _token(outbox)

    got = client.post(REDEEM, json={"token": token, "provider_ref": "prov-1"})
    assert got.status_code == 200 and got.json()["fields"] == {"name": "Test User"}  # no email

    again = client.post(REDEEM, json={"token": token, "provider_ref": "prov-1"})      # T32
    assert again.status_code == 403


def test_redeem_wrong_provider_denied(client, world, outbox):
    _ready_case(client, world)
    pid = _grant(client, world).json()["permission_id"]
    client.post(f"{BASE}/cases/{world[2].id}/release", headers={"Idempotency-Key": "idem-key-0002"}, cookies=auth_user_cookie(world[1]),
                json={"permission_id": pid, "agreement_id": world[3].id, "fields": ["name"]})
    token = _token(outbox)
    assert client.post(REDEEM, json={"token": token, "provider_ref": "prov-2"}).status_code == 403


def test_revoke_before_release_blocks_disclosure(client, world):  # T29
    _ready_case(client, world)
    pid = _grant(client, world).json()["permission_id"]
    cookies = auth_user_cookie(world[1])
    assert client.post(f"{BASE}/cases/{world[2].id}/permissions/{pid}/revoke", cookies=cookies).status_code == 200
    rel = client.post(f"{BASE}/cases/{world[2].id}/release", headers={"Idempotency-Key": "idem-key-0003"}, cookies=cookies,
                      json={"permission_id": pid, "agreement_id": world[3].id, "fields": ["name"]})
    assert rel.status_code == 403
    assert "Your information remains private" in rel.json()["detail"]["message"]


def test_permission_refused_before_provider_verified(client, world):  # T28 / SS8
    res = _grant(client, world)  # case still TERMS_ACCEPTED
    assert res.status_code == 409


def test_unshareable_field_rejected(client, world):  # T31
    _ready_case(client, world)
    res = _grant(client, world, fields=("name", "id_document"))
    assert res.status_code == 422


def test_other_users_case_is_hidden(client, world, db_session):
    other = _make_user(db_session, email="someone-else@example.test")
    res = client.post(f"{BASE}/cases/{world[2].id}/permissions", cookies=auth_user_cookie(other),
                      json={"provider_ref": "prov-1", "field_set": ["name"]})
    assert res.status_code == 404


def test_release_blocked_when_market_not_approved(client, world, db_session):  # T34
    from app.models.external_search import ExternalMarketLegalPack
    _ready_case(client, world)
    pid = _grant(client, world).json()["permission_id"]
    db_session.query(ExternalMarketLegalPack).update({"direct_contact_release_enabled": False})
    db_session.flush()
    rel = client.post(f"{BASE}/cases/{world[2].id}/release", headers={"Idempotency-Key": "idem-key-0004"}, cookies=auth_user_cookie(world[1]),
                      json={"permission_id": pid, "agreement_id": world[3].id, "fields": ["name"]})
    assert rel.status_code == 403 and "MARKET_NOT_APPROVED" in rel.json()["detail"]["reasons"]


def test_release_requires_login(client, world):
    assert client.post(f"{BASE}/cases/{world[2].id}/release",
                       json={"permission_id": 1, "agreement_id": 1, "fields": ["name"]}).status_code == 401


# --- token delivery -----------------------------------------------------------


def test_delivery_email_has_link_but_no_renter_data(client, world, outbox):
    _ready_case(client, world)
    pid = _grant(client, world).json()["permission_id"]
    client.post(f"{BASE}/cases/{world[2].id}/release", headers={"Idempotency-Key": "idem-key-0005"}, cookies=auth_user_cookie(world[1]),
                json={"permission_id": pid, "agreement_id": world[3].id, "fields": ["name", "email"]})
    mail = outbox[-1]
    assert "/provider/introduction?token=" in mail["cta_url"] and "ref=prov-1" in mail["cta_url"]
    text = " ".join([mail["subject"], mail["heading"], *mail["body_lines"]])
    assert "Test User" not in text and "renter-api@example.test" not in text


def test_undeliverable_provider_means_nothing_is_released(client, world, outbox):  # ZR-EXT-004
    from app.models.external_release import IntroductionRelease
    _ready_case(client, world)
    world[0].get(ExternalOpportunity, world[2].opportunity_id).provider_contact_encrypted = encrypt_optional("no-email-here")
    world[0].flush()
    pid = _grant(client, world).json()["permission_id"]
    rel = client.post(f"{BASE}/cases/{world[2].id}/release", headers={"Idempotency-Key": "idem-key-0006"}, cookies=auth_user_cookie(world[1]),
                      json={"permission_id": pid, "agreement_id": world[3].id, "fields": ["name"]})
    assert rel.status_code == 409 and "approved channel" in rel.json()["detail"]
    assert "token" not in rel.text and outbox == []
    assert world[0].query(IntroductionRelease).count() == 0
