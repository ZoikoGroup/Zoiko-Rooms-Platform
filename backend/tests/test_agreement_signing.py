"""In-house signing of the provider agreement: evidence, refusals, one path to EXECUTED."""

from __future__ import annotations

import time
from datetime import datetime, timezone

import pytest

from app.core.config import settings
from app.models.external_search import ExternalMarketLegalPack, ExternalOpportunity, ProviderOutreach
from app.services import agreement_signing as S
from app.services.external_case_sync import sync_case
from app.services.external_search_crypto import encrypt_optional
from app.services.provider_agreement_service import maybe_send_agreement
from app.services.provider_agreement_text import SCHEDULE_REQUIRED
from app.services.source_rights_registry import registry
from tests.conftest import _make_user

pytestmark = pytest.mark.usefixtures("external_activated")
NOW = lambda: datetime.now(timezone.utc)  # noqa: E731
BASE = "/api/public/external-release/agreement"
GOOD_NAME = "Alex Morgan"


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    registry._cache = {"s1": {"source_id": "s1", "tier": "B", "allow_fallback": True, "is_active": True,
                              "masking_permitted": True, "permitted_fields": ["approx_location"]}}
    monkeypatch.setattr(settings, "esign_provider", "internal")
    monkeypatch.setattr(settings, "public_room_search_rate_limit_max", 1000)
    monkeypatch.setattr("app.core.mailer.send_email", lambda *a, **k: True)
    yield
    registry._cache = None


@pytest.fixture
def sent(db_session):
    """An agreement sent for in-house signing."""
    user = _make_user(db_session, email="sign-renter@example.test")
    opp = ExternalOpportunity(market_code="GB", external_opportunity_id="opp-sign-1", source_id="s1",
                              status="PROVIDER_ACCEPTED", verification_status="NOT_VERIFIED_BY_ZOIKO_ROOMS",
                              discovered_by_user_id=user.id, provider_name="Acme Lettings",
                              provider_contact_encrypted=encrypt_optional("agent@acme.test"))
    db_session.add(opp)
    db_session.flush()
    db_session.add(ProviderOutreach(
        opportunity_id=opp.id, requested_by_user_id=user.id, channel="EMAIL", outreach_status="SENT",
        outreach_sent_at=NOW(), provider_response="ACCEPTED", acceptance_terms_version="1",
        acceptance_model="CLAIM_AND_LIST", provider_contact_confirmed_at=NOW()))
    db_session.query(ExternalMarketLegalPack).update({"agreement_schedule": {k: f"v-{k}" for k in SCHEDULE_REQUIRED}})
    db_session.flush()
    case = sync_case(db_session, opp)
    agr = maybe_send_agreement(db_session, case, opp)
    assert agr is not None
    return db_session, case, agr, S.make_signing_token(agr.id)


def _sign(sent, **over):
    db, _, agr, token = sent
    args = dict(typed_name=GOOD_NAME, accepted=True, document_hash=agr.document_hash)
    return S.sign(db, token, **{**args, **over})


# --- token -------------------------------------------------------------------


def test_token_round_trip_expiry_and_forgery():
    t = S.make_signing_token(7)
    assert S.read_signing_token(t) == 7
    with pytest.raises(S.SigningDenied) as e:
        S.read_signing_token(t, now=time.time() + 15 * 86400)
    assert e.value.code == "LINK_EXPIRED"
    for bad in ("", "abc", t[:-3] + "xyz", "x." + t.split(".")[1]):
        with pytest.raises(S.SigningDenied) as e:
            S.read_signing_token(bad)
        assert e.value.code == "LINK_INVALID"


# --- signing -----------------------------------------------------------------


def test_view_shows_the_exact_snapshot(sent):
    v = S.view(sent[0], sent[3])
    assert v["document_text"] == sent[2].document_text and v["document_hash"] == sent[2].document_hash


def test_signing_records_evidence_and_executes_through_the_one_path(sent):
    db, case, agr, _ = sent
    signed = _sign(sent, ip="203.0.113.9", user_agent="Mozilla/5.0")
    assert signed.status == "EXECUTED" and signed.signature_verified and signed.executed_at
    assert case.state == "AGREEMENT_EXECUTED"
    ev = signed.signature_evidence
    assert ev["method"] == "SIMPLE_ESIGN" and ev["contact_control"] == "emailed_signing_link"
    assert ev["document_hash"] == agr.document_hash and ev["accepted"] is True
    assert ev["ip"] == "203.0.113.9" and ev["signed_at"]
    assert signed.signed_name == GOOD_NAME


def test_second_signature_is_refused(sent):
    _sign(sent)
    with pytest.raises(S.SigningDenied) as e:
        _sign(sent)
    assert e.value.code == "ALREADY_SIGNED"


@pytest.mark.parametrize("over,code", [
    ({"accepted": False}, "ACCEPTANCE_REQUIRED"),
    ({"typed_name": ""}, "FULL_NAME_REQUIRED"),
    ({"typed_name": "Alex"}, "FULL_NAME_REQUIRED"),          # a full legal name, not one word
    ({"typed_name": "[Provider name]"}, "FULL_NAME_REQUIRED"),
    ({"document_hash": "0" * 64}, "DOCUMENT_CHANGED"),       # they must have seen exactly this text
])
def test_signing_refusals_leave_the_agreement_unsigned(sent, over, code):
    with pytest.raises(S.SigningDenied) as e:
        _sign(sent, **over)
    assert e.value.code == code
    assert sent[2].status == "DRAFT" and not sent[2].signature_verified and sent[2].signed_name is None


def test_a_vendor_envelope_cannot_be_signed_in_house(sent):
    db, _, agr, token = sent
    agr.envelope_ref = "vendor-123"
    with pytest.raises(S.SigningDenied) as e:
        S.sign(db, token, typed_name=GOOD_NAME, accepted=True, document_hash=agr.document_hash)
    assert e.value.code == "LINK_INVALID"


def test_expired_or_other_agreements_link_is_refused(sent):
    db, _, agr, _ = sent
    old = S.make_signing_token(agr.id, now=time.time() - 20 * 86400)
    with pytest.raises(S.SigningDenied) as e:
        S.sign(db, old, typed_name=GOOD_NAME, accepted=True, document_hash=agr.document_hash)
    assert e.value.code == "LINK_EXPIRED"
    with pytest.raises(S.SigningDenied):
        S.view(db, S.make_signing_token(agr.id + 999))


def test_decline_terminates_and_closes_the_case(sent):
    db, case, agr, token = sent
    S.decline(db, token)
    assert agr.status == "TERMINATED" and case.state == "DECLINED" and not agr.signature_verified


# --- routes ------------------------------------------------------------------


def test_routes_view_then_sign(client, sent):
    db, case, agr, token = sent
    view = client.post(f"{BASE}/view", json={"token": token})
    assert view.status_code == 200 and view.json()["document_hash"] == agr.document_hash
    res = client.post(f"{BASE}/sign", json={"token": token, "typed_name": GOOD_NAME, "accepted": True,
                                            "document_hash": view.json()["document_hash"]})
    assert res.status_code == 200 and res.json() == {"signed": True}
    db.expire_all()
    assert agr.status == "EXECUTED" and agr.signature_evidence["user_agent"]  # the browser agent is recorded
    again = client.post(f"{BASE}/sign", json={"token": token, "typed_name": GOOD_NAME, "accepted": True,
                                              "document_hash": agr.document_hash})
    assert again.status_code == 409


@pytest.mark.parametrize("payload,code", [
    ({"typed_name": "Alex Morgan", "accepted": False}, 422),
    ({"typed_name": "Alex", "accepted": True}, 422),
])
def test_routes_refuse_bad_signatures(client, sent, payload, code):
    res = client.post(f"{BASE}/sign", json={"token": sent[3], "document_hash": sent[2].document_hash, **payload})
    assert res.status_code == code


def test_routes_refuse_forged_stale_and_changed(client, sent):
    assert client.post(f"{BASE}/view", json={"token": "x" * 40}).status_code == 403
    old = S.make_signing_token(sent[2].id, now=time.time() - 20 * 86400)
    assert client.post(f"{BASE}/view", json={"token": old}).status_code == 410
    res = client.post(f"{BASE}/sign", json={"token": sent[3], "typed_name": GOOD_NAME, "accepted": True,
                                            "document_hash": "f" * 64})
    assert res.status_code == 409 and "changed" in res.json()["detail"]


def test_route_decline(client, sent):
    res = client.post(f"{BASE}/decline", json={"token": sent[3]})
    assert res.status_code == 200
    sent[0].expire_all()
    assert sent[2].status == "TERMINATED"


def test_signed_agreement_satisfies_the_release_gates_about_the_agreement(sent):
    """After signing, the release gates see an executed, verified agreement."""
    from app.services.external_conversion import ReleaseFacts, release_blockers
    signed = _sign(sent)
    blockers = release_blockers(ReleaseFacts(agreement_executed_effective=signed.status == "EXECUTED",
                                             agreement_signature_verified=signed.signature_verified))
    assert "AGREEMENT_NOT_EXECUTED" not in blockers and "AGREEMENT_SIGNATURE_UNVERIFIED" not in blockers
