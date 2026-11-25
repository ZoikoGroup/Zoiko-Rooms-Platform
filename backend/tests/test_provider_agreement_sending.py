"""Sending the provider agreement for e-signature (ZR-PARTNER-001 SS9) and the
scheduled job that does it. Vendor-neutral: a fake provider stands in."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone

import httpx
import pytest

from app.core.config import settings
from app.models.external_release import ExternalConversionCase, ProviderAgreement
from app.models.external_search import ExternalMarketLegalPack, ExternalOpportunity, ProviderOutreach
from app.services import esign_provider, esign_webhook
from app.services.esign_provider import ESignError, ESignNotConfigured
from app.services.external_case_sync import sync_case
from app.services.external_search_crypto import encrypt_optional
from app.services.provider_agreement_text import SCHEDULE_REQUIRED
from app.services.provider_agreement_service import maybe_send_agreement, process_pending_agreements, provider_ref_for
from app.services.scheduled_jobs import JOBS
from app.services.source_rights_registry import registry
from tests.conftest import _make_user

pytestmark = pytest.mark.usefixtures("external_activated")
NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


FULL_SCHEDULE = {k: f"Value for {k}" for k in SCHEDULE_REQUIRED}


class FakeProvider:
    def __init__(self, fail: bool = False):
        self.fail, self.sent = fail, []

    def send(self, **kw):
        if self.fail:
            raise ESignError("down")
        self.sent.append(kw)
        return f"env-{len(self.sent)}"


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    registry._cache = {"s1": {"source_id": "s1", "tier": "B", "allow_fallback": True, "is_active": True,
                              "masking_permitted": True, "permitted_fields": ["approx_location"]}}
    yield
    registry._cache = None
    esign_provider._FACTORIES.pop("fake", None)


@pytest.fixture
def fake(monkeypatch):
    prov = FakeProvider()
    esign_provider.register_esign_provider("fake", lambda: prov)
    monkeypatch.setattr(settings, "esign_provider", "fake")
    return prov


@pytest.fixture
def accepted(db_session):
    """A provider who accepted our terms: the case reaches TERMS_ACCEPTED."""
    user = _make_user(db_session, email="agr-renter@example.test")
    opp = ExternalOpportunity(market_code="GB", external_opportunity_id="opp-agr-1", source_id="s1",
                              status="PROVIDER_ACCEPTED", verification_status="NOT_VERIFIED_BY_ZOIKO_ROOMS",
                              discovered_by_user_id=user.id, provider_name="Acme Lettings",
                              provider_contact_encrypted=encrypt_optional("agent@acme.test"))
    db_session.add(opp)
    db_session.flush()
    db_session.add(ProviderOutreach(
        opportunity_id=opp.id, requested_by_user_id=user.id, channel="EMAIL", outreach_status="SENT",
        outreach_sent_at=NOW(), provider_response="ACCEPTED", acceptance_terms_version="1",
        acceptance_model="CLAIM_AND_LIST", provider_contact_confirmed_at=NOW()))
    db_session.flush()
    # Legal's Schedule A for the market: without it nothing is ever sent.
    db_session.query(ExternalMarketLegalPack).update({"agreement_schedule": dict(FULL_SCHEDULE)})
    db_session.flush()
    case = sync_case(db_session, opp)
    assert case.state == "TERMS_ACCEPTED"
    return db_session, opp, case


# --- adapter -----------------------------------------------------------------


def test_no_provider_configured_means_nothing_can_be_sent(monkeypatch):
    monkeypatch.setattr(settings, "esign_provider", "")
    with pytest.raises(ESignNotConfigured):
        esign_provider.get_esign_provider()
    monkeypatch.setattr(settings, "esign_provider", "http")  # named but not set up
    monkeypatch.setattr(settings, "esign_api_url", "")
    with pytest.raises(ESignNotConfigured):
        esign_provider.get_esign_provider()


def test_http_adapter_sends_the_documented_contract(monkeypatch):
    calls = {}

    def fake_post(url, headers, json, timeout):  # noqa: A002
        calls.update(url=url, headers=headers, body=json)
        return httpx.Response(200, json={"envelope_ref": "env-xyz"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(settings, "esign_provider", "http")
    monkeypatch.setattr(settings, "esign_api_url", "https://sign.example.test/")
    monkeypatch.setattr(settings, "esign_api_key", "k")
    ref = esign_provider.get_esign_provider().send(signer_email="a@b.test", reference="r1", terms_version="1", market="GB")
    assert ref == "env-xyz" and calls["url"] == "https://sign.example.test/envelopes"
    assert calls["headers"]["Authorization"] == "Bearer k"
    assert calls["body"] == {"signer_email": "a@b.test", "reference": "r1", "terms_version": "1", "market": "GB"}


def test_http_adapter_errors_become_esign_error(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(ESignError):
        esign_provider.HttpEsignProvider("https://x.test", "k").send(signer_email="a@b.test", reference="r", terms_version="1", market="GB")

    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json={}, request=httpx.Request("POST", "https://x.test")))
    with pytest.raises(ESignError):
        esign_provider.HttpEsignProvider("https://x.test", "k").send(signer_email="a@b.test", reference="r", terms_version="1", market="GB")


# --- sending -----------------------------------------------------------------


def test_sends_once_with_no_fee_and_a_stable_provider_ref(accepted, fake):
    db, opp, case = accepted
    agr = maybe_send_agreement(db, case, opp)
    assert agr.status == "DRAFT" and agr.envelope_ref == "env-1" and not agr.signature_verified
    assert agr.fee_schedule_ref is None  # no invented prices
    assert agr.provider_ref == provider_ref_for("agent@acme.test") and "agent@acme.test" not in agr.provider_ref
    assert fake.sent[0]["signer_email"] == "agent@acme.test"
    assert maybe_send_agreement(db, case, opp) is None and len(fake.sent) == 1  # idempotent


def test_not_sent_before_terms_are_accepted(accepted, fake):
    db, opp, case = accepted
    case.state = "INVITED"
    assert maybe_send_agreement(db, case, opp) is None and fake.sent == []


def test_not_sent_without_pack_email_or_provider(accepted, fake, monkeypatch):
    db, opp, case = accepted
    monkeypatch.setattr(settings, "esign_provider", "")
    assert maybe_send_agreement(db, case, opp) is None
    monkeypatch.setattr(settings, "esign_provider", "fake")
    opp.provider_contact_encrypted = encrypt_optional("not-an-email")
    assert maybe_send_agreement(db, case, opp) is None
    opp.provider_contact_encrypted = encrypt_optional("agent@acme.test")
    db.query(ExternalMarketLegalPack).update({"provider_outreach_enabled": False})
    db.flush()
    assert maybe_send_agreement(db, case, opp) is None
    assert fake.sent == []


def test_provider_failure_leaves_no_half_sent_record(accepted, monkeypatch):
    db, opp, case = accepted
    esign_provider.register_esign_provider("fake", lambda: FakeProvider(fail=True))
    monkeypatch.setattr(settings, "esign_provider", "fake")
    assert maybe_send_agreement(db, case, opp) is None
    assert db.query(ProviderAgreement).count() == 0  # the next run can retry


def test_sent_agreement_is_executed_only_by_the_signed_callback(accepted, fake, monkeypatch):
    db, opp, case = accepted
    agr = maybe_send_agreement(db, case, opp)
    monkeypatch.setattr(settings, "esign_webhook_secret", "s3cret")
    body = json.dumps({"envelope_ref": agr.envelope_ref, "status": "completed"}).encode()
    ts = int(time.time())
    esign_webhook.verify_signature(f"t={ts},v1={esign_webhook.sign('s3cret', ts, body)}", body)
    assert esign_webhook.apply_event(db, body) == "applied"
    assert agr.status == "EXECUTED" and agr.signature_verified and case.state == "AGREEMENT_EXECUTED"


# --- scheduled job -------------------------------------------------------------


def test_job_is_registered_and_sends_for_accepted_providers(accepted, fake):
    db, opp, case = accepted
    assert "send_provider_agreements" in [name for name, _ in JOBS]
    assert process_pending_agreements(db) == 1
    assert process_pending_agreements(db) == 0  # nothing new on the next tick
    assert db.query(ExternalConversionCase).count() == 1


def test_job_does_nothing_when_outreach_flag_is_off(accepted, fake):
    from app.models.feature_flag import FeatureFlag
    db, opp, case = accepted
    db.query(FeatureFlag).filter_by(name="external.provider_outreach").update({"value": False})
    db.flush()
    assert process_pending_agreements(db) == 0 and fake.sent == []


# --- the agreement text that is sent ---------------------------------------------


def test_the_exact_text_is_snapshotted_with_its_hash(accepted, fake):
    from app.services.provider_agreement_text import document_hash
    db, opp, case = accepted
    agr = maybe_send_agreement(db, case, opp)
    assert agr.document_text.startswith("REFERRAL SERVICES AGREEMENT")
    assert "Acme Lettings" in agr.document_text and "Zoiko Realty Group Inc." in agr.document_text
    assert agr.document_hash == document_hash(agr.document_text)
    assert "[" not in agr.document_text


@pytest.mark.parametrize("schedule", [None, {}, {**FULL_SCHEDULE, "governing_law": "[Governing law]"},
                                      {k: v for k, v in FULL_SCHEDULE.items() if k != "dispute_route"}])
def test_nothing_is_sent_while_schedule_a_is_incomplete(accepted, fake, schedule):
    db, opp, case = accepted
    db.query(ExternalMarketLegalPack).update({"agreement_schedule": schedule})
    db.flush()
    assert maybe_send_agreement(db, case, opp) is None
    assert fake.sent == [] and db.query(ProviderAgreement).count() == 0


def test_internal_adapter_emails_a_personal_signing_link(accepted, monkeypatch):
    from urllib.parse import parse_qs, urlparse
    db, opp, case = accepted
    sent = []
    monkeypatch.setattr("app.core.mailer.send_email", lambda to, subject, **kw: sent.append((to, kw)) or True)
    monkeypatch.setattr(settings, "esign_provider", "internal")
    agr = maybe_send_agreement(db, case, opp)
    assert agr.envelope_ref.startswith("int-")
    to, kw = sent[0]
    assert to == "agent@acme.test" and kw["cta_label"] == "Review and sign"
    assert "/provider/agreement?token=" in kw["cta_url"]
    assert "Acme" not in " ".join(kw["body_lines"])  # the email itself carries no agreement text or renter data
    assert parse_qs(urlparse(kw["cta_url"]).query)["token"][0]


def test_internal_adapter_failure_leaves_no_agreement(accepted, monkeypatch):
    db, opp, case = accepted
    monkeypatch.setattr("app.core.mailer.send_email", lambda *a, **k: False)
    monkeypatch.setattr(settings, "esign_provider", "internal")
    assert maybe_send_agreement(db, case, opp) is None
    assert db.query(ProviderAgreement).count() == 0
