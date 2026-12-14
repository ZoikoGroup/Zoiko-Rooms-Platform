"""ZR-EXT-OC-002 (Document 02) controls: contact decision (Q03-Q15), idempotent release with receipts and outbox
(Q29-Q38), late re-checks, withdrawal and exposure, and the Appendix A switches."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models.external_release import (
    ContactDecision, IntroductionReceipt, IntroductionRelease, PartnerEventOutbox,
)
from app.models.external_search import (
    ExternalMarketLegalPack, ExternalOpportunity, ProviderOutreach, ProviderSuppression,
)
from app.services import contact_policy as cp
from app.services import introduction_outbox as ob
from app.services.external_search_crypto import encrypt_optional
from app.services.provider_journey import contact_hash
from app.services.source_rights_registry import registry
from tests.conftest import _make_user, auth_user_cookie
from tests.test_external_release_api import (  # noqa: F401  (fixtures and helpers reused as-is)
    BASE, REDEEM, _env, _execute, _grant, _ready_case, _token, outbox, world,
)

pytestmark = pytest.mark.usefixtures("external_activated")

NOW = datetime.now(timezone.utc)


def _rule(sid="s1", **kw):
    base = {"source_id": sid, "tier": "A", "allow_fallback": True, "masking_permitted": True, "is_active": True,
            "acquisition_mode": "LICENSED_API", "territories": ["GB", "US"], "permitted_fields": ["approx_location"],
            "cache_ttl_seconds": 86400, "allow_direct_contact": True, "outreach_channels": ["EMAIL"]}
    base.update(kw)
    return base


def _lead(db, *, sid="s1", market="GB", contact="agent@acme.test", kind="LISTING_OFFICE", n=1):
    opp = ExternalOpportunity(
        market_code=market, external_opportunity_id=f"oc-{sid}-{n}", source_id=sid, status="EXTERNAL_DISCOVERED",
        provider_contact_encrypted=encrypt_optional(contact) if contact else None, contact_kind=kind,
    )
    db.add(opp)
    db.flush()
    return opp


def _decide(db, opp, **kw):
    registry._cache = {opp.source_id: _rule(opp.source_id)}
    return cp.decide_contact(db, opp, template_version="ZR-OUTREACH-2.0", **kw)


@pytest.fixture(autouse=True)
def _reset_registry():
    yield
    registry._cache = None


# -- contact decision -----------------------------------------------------------------------------

def test_a_corporate_agency_with_everything_in_place_is_allowed_and_leaves_a_receipt(db_session):
    d = _decide(db_session, _lead(db_session))
    assert d.allowed and d.subscriber_class == "CORPORATE" and d.channel == "EMAIL" and d.receipt_id
    row = db_session.get(ContactDecision, d.receipt_id)
    assert row.decision == "CONTACT_ALLOWED" and row.policy_version == cp.POLICY_VERSION


def test_switches_default_off_block_everything(db_session, monkeypatch):
    monkeypatch.setattr(settings, "external_provider_outreach_enabled", False)
    d = _decide(db_session, _lead(db_session))
    assert not d.allowed and "OUTREACH_SWITCH_OFF" in d.reasons


def test_rentcast_needs_its_own_switch(db_session, monkeypatch):
    monkeypatch.setattr(settings, "rentcast_outreach_enabled", False)
    d = _decide(db_session, _lead(db_session, sid="rentcast"))
    assert "RENTCAST_OUTREACH_SWITCH_OFF" in d.reasons


def test_q06_q08_no_contact_or_only_an_address_is_unresolved_and_nothing_is_guessed(db_session):
    none = _decide(db_session, _lead(db_session, contact=None, n=1))
    assert none.decision == cp.UNRESOLVED and "NO_CONTACT_ON_FILE" in none.reasons and none.channel is None
    postal = _decide(db_session, _lead(db_session, contact="12 Owner Rd, Dallas TX 75201", n=2))
    assert postal.decision == cp.UNRESOLVED and "NO_EMAIL_FOR_EMAIL_CHANNEL" in postal.reasons
    phone = _decide(db_session, _lead(db_session, contact="+1 214 555 0100", n=3))
    assert phone.decision == cp.UNRESOLVED


@pytest.mark.parametrize("kind", ["LISTING_AGENT", None])
def test_q09_q11_an_individual_or_unknown_subscriber_is_blocked_unless_legal_allows(db_session, kind):
    db_session.query(ExternalMarketLegalPack).update({"allow_individual_outreach": False})
    opp = _lead(db_session, kind=kind)
    d = _decide(db_session, opp)
    assert d.subscriber_class == "INDIVIDUAL" and "SUBSCRIBER_INDIVIDUAL_NOT_ALLOWED" in d.reasons and not d.allowed
    db_session.query(ExternalMarketLegalPack).update({"allow_individual_outreach": True})
    assert "SUBSCRIBER_INDIVIDUAL_NOT_ALLOWED" not in _decide(db_session, opp).reasons


def test_q10_a_corporate_listing_office_is_not_blocked_as_an_individual(db_session):
    db_session.query(ExternalMarketLegalPack).update({"allow_individual_outreach": False})
    assert _decide(db_session, _lead(db_session, kind="LISTING_OFFICE")).allowed


def test_a_contact_with_unknown_origin_is_not_used(db_session):
    registry._cache = {"s1": _rule()}
    opp = _lead(db_session, kind=None)
    assert "CONTACT_PROVENANCE_UNKNOWN" in cp.decide_contact(db_session, opp, template_version="ZR-OUTREACH-2.0").reasons


def test_q12_us_email_needs_a_postal_address(db_session):
    db_session.query(ExternalMarketLegalPack).filter_by(market_code="US").update({"sender_postal_address": ""})
    assert "SENDER_POSTAL_ADDRESS_MISSING" in _decide(db_session, _lead(db_session, market="US")).reasons


def test_lawful_basis_and_notice_must_be_documented(db_session):
    db_session.query(ExternalMarketLegalPack).update({"lawful_basis_note": ""})
    assert "LAWFUL_BASIS_NOT_DOCUMENTED" in _decide(db_session, _lead(db_session)).reasons


def test_q15_a_market_without_an_approved_pack_gets_no_contact(db_session):
    d = _decide(db_session, _lead(db_session, market="ZZ"))
    assert "MARKET_NOT_APPROVED_FOR_OUTREACH" in d.reasons and not d.allowed


def test_an_unapproved_template_is_refused(db_session):
    registry._cache = {"s1": _rule()}
    d = cp.decide_contact(db_session, _lead(db_session), template_version="DRAFT-9")
    assert "TEMPLATE_NOT_APPROVED" in d.reasons


def test_q13_a_suppressed_contact_stays_suppressed_through_a_second_source(db_session):
    db_session.add(ProviderSuppression(contact_hash=contact_hash("agent@acme.test"), reason="OPT_OUT"))
    db_session.flush()
    for sid in ("s1", "s2"):
        assert "SUPPRESSED" in _decide(db_session, _lead(db_session, sid=sid, n=7)).reasons


def test_one_invitation_per_counterparty_across_listings_and_sources(db_session):
    first = _lead(db_session, sid="s1", n=1)
    db_session.add(ProviderOutreach(opportunity_id=first.id, requested_by_user_id=_make_user(db_session).id, channel="EMAIL",
                                    outreach_status="SENT", outreach_sent_at=NOW - timedelta(days=2)))
    db_session.flush()
    second = _lead(db_session, sid="s2", n=2)             # same contact, another source and listing
    assert "FREQUENCY_CAP_REACHED" in _decide(db_session, second).reasons


def test_q14_a_queued_message_is_cancelled_when_the_provider_opts_out_before_sending(db_session):
    from app.services.outreach_worker import outreach_worker

    opp = _lead(db_session)
    registry._cache = {"s1": _rule()}
    po = ProviderOutreach(opportunity_id=opp.id, requested_by_user_id=_make_user(db_session).id, channel="EMAIL",
                          outreach_status="PENDING")
    db_session.add(po)
    db_session.add(ProviderSuppression(contact_hash=contact_hash("agent@acme.test"), reason="OPT_OUT"))
    db_session.flush()
    sent = outreach_worker.process_pending_outreach(db_session, dispatch=lambda *_: "msg-1")
    assert sent == 0 and po.outreach_status == "SUPPRESSED"


# -- introduction: idempotency, receipts, outbox ---------------------------------------------------

def _release(client, world, pid, key, fields=("name",)):
    return client.post(f"{BASE}/cases/{world[2].id}/release", headers={"Idempotency-Key": key},
                       cookies=auth_user_cookie(world[1]),
                       json={"permission_id": pid, "agreement_id": world[3].id, "fields": list(fields)})


def _ready(client, world):
    _ready_case(client, world)
    return _grant(client, world).json()["permission_id"]


def test_the_idempotency_key_is_required(client, world):
    pid = _ready(client, world)
    res = client.post(f"{BASE}/cases/{world[2].id}/release", cookies=auth_user_cookie(world[1]),
                      json={"permission_id": pid, "agreement_id": world[3].id, "fields": ["name"]})
    assert res.status_code == 422


def test_q32_the_same_key_releases_and_sends_once(client, world, outbox):
    pid = _ready(client, world)
    one = _release(client, world, pid, "same-key-0001")
    two = _release(client, world, pid, "same-key-0001")
    assert one.status_code == 200 and two.status_code == 200 and two.json()["replayed"] is True
    assert two.json()["release_id"] == one.json()["release_id"] and len(outbox) == 1
    db = world[0]
    assert db.query(IntroductionRelease).count() == 1 and db.query(IntroductionReceipt).count() == 1


def test_the_receipt_holds_gate_results_and_field_keys_never_values(client, world, outbox):
    pid = _ready(client, world)
    assert _release(client, world, pid, "receipt-key-01", fields=("name", "email")).status_code == 200
    r = world[0].query(IntroductionReceipt).one()
    assert r.gate_results == {g: True for g in ob.GATES} and len(r.gate_hash) == 64
    assert r.field_keys == ["email", "name"] and r.delivery_state == "DELIVERED" and r.delivered_at is not None
    dump = str(r.gate_results) + str(r.field_keys) + r.data_retention_rule
    assert world[1].email not in dump and world[1].full_name not in dump


def test_q38_release_receipt_and_outbox_event_exist_together_and_the_token_is_wiped_after_delivery(client, world, outbox):
    pid = _ready(client, world)
    assert _release(client, world, pid, "outbox-key-001").status_code == 200
    ev = world[0].query(PartnerEventOutbox).one()
    assert ev.state == "DELIVERED" and ev.payload_encrypted is None and ev.attempt_count == 1


def test_q33_a_failed_send_stays_pending_and_the_worker_retries_without_a_duplicate(client, world, monkeypatch):
    calls: list[str] = []
    state = {"ok": False}

    def flaky(to, subject, **kw):
        calls.append(to)
        return state["ok"]

    monkeypatch.setattr("app.services.release_delivery.send_email", flaky)
    pid = _ready(client, world)
    res = _release(client, world, pid, "flaky-key-0001")
    assert res.status_code == 200 and res.json()["status"] == "QUEUED"
    db = world[0]
    assert db.query(PartnerEventOutbox).one().state == "PENDING"
    state["ok"] = True
    assert ob.process_outbox(db) == {"DELIVERED": 1}
    assert ob.process_outbox(db) == {}                      # nothing left: no blind second send
    assert len(calls) == 2 and db.query(IntroductionReceipt).one().delivery_state == "DELIVERED"


def test_q37_authority_revoked_before_delivery_cancels_the_release(client, world, monkeypatch):
    monkeypatch.setattr("app.services.release_delivery.send_email", lambda *a, **k: False)
    pid = _ready(client, world)
    assert _release(client, world, pid, "revoke-auth-001").json()["status"] == "QUEUED"
    db = world[0]
    opp = db.query(ExternalOpportunity).one()
    assert ob.revoke_authority(db, opp) == 1
    assert ob.process_outbox(db) == {}                       # already cancelled: nothing to send
    assert db.query(IntroductionReceipt).one().delivery_state == "CANCELLED"
    assert db.query(IntroductionRelease).one().revoked_at is not None


def test_q23_an_agreement_that_expired_before_delivery_blocks_it(client, world, monkeypatch):
    monkeypatch.setattr("app.services.release_delivery.send_email", lambda *a, **k: False)
    pid = _ready(client, world)
    assert _release(client, world, pid, "expired-agr-001").json()["status"] == "QUEUED"
    db = world[0]
    world[3].effective_until = NOW - timedelta(days=1)
    db.flush()
    assert ob.process_outbox(db) == {"CANCELLED": 1}
    assert db.query(PartnerEventOutbox).one().last_error.startswith("AGREEMENT_NOT_EXECUTED")


# -- retrieval, revocation, exposure ---------------------------------------------------------------

def _redeem(client, token):
    return client.post(REDEEM, json={"token": token, "provider_ref": "prov-1"})


def test_q28_revoked_before_retrieval_gives_the_provider_nothing(client, world, outbox):
    pid = _ready(client, world)
    assert _release(client, world, pid, "revoke-early-01").status_code == 200
    tok = _token(outbox)
    assert client.post(f"{BASE}/cases/{world[2].id}/permissions/{pid}/revoke",
                       cookies=auth_user_cookie(world[1])).status_code == 200
    assert _redeem(client, tok).status_code == 403
    assert world[0].query(IntroductionRelease).one().used_at is None


def test_q29_revoked_after_retrieval_is_recorded_as_an_exposure_and_blocks_more_access(client, world, outbox):
    pid = _ready(client, world)
    assert _release(client, world, pid, "revoke-late-001").status_code == 200
    tok = _token(outbox)
    assert _redeem(client, tok).status_code == 200
    assert client.post(f"{BASE}/cases/{world[2].id}/permissions/{pid}/revoke",
                       cookies=auth_user_cookie(world[1])).status_code == 200
    world[0].expire_all()
    rel = world[0].query(IntroductionRelease).one()
    assert rel.exposure_logged_at is not None and rel.revoked_at is not None
    assert _redeem(client, tok).status_code == 403            # no second look


def test_q30_a_room_rented_before_retrieval_blocks_it(client, world, outbox):
    pid = _ready(client, world)
    assert _release(client, world, pid, "rented-first-01").status_code == 200
    tok = _token(outbox)
    opp = world[0].query(ExternalOpportunity).one()
    opp.listing_status, opp.room_availability = "INACTIVE", "UNAVAILABLE"
    world[0].flush()
    assert _redeem(client, tok).status_code == 403


def test_q37_authority_lost_before_retrieval_blocks_it(client, world, outbox):
    pid = _ready(client, world)
    assert _release(client, world, pid, "lost-auth-0001").status_code == 200
    tok = _token(outbox)
    ob.revoke_authority(world[0], world[0].query(ExternalOpportunity).one())
    world[0].flush()
    assert _redeem(client, tok).status_code == 403


def test_the_permission_records_the_notice_and_policy_it_was_given_under(client, world):
    pid = _ready(client, world)
    from app.models.external_release import RenterDisclosurePermission

    perm = world[0].get(RenterDisclosurePermission, pid)
    assert perm.notice_version and perm.policy_version == cp.POLICY_VERSION


# -- Appendix A switches --------------------------------------------------------------------------

def test_disclosure_switch_off_means_no_permission_and_no_release(client, world, monkeypatch):
    _ready_case(client, world)
    monkeypatch.setattr(settings, "renter_prospect_disclosure_enabled", False)
    assert _grant(client, world).status_code == 403
    assert _release(client, world, 1, "switch-off-0001").status_code == 403


def test_secure_inbox_switch_off_means_no_retrieval(client, world, outbox, monkeypatch):
    pid = _ready(client, world)
    assert _release(client, world, pid, "inbox-off-00001").status_code == 200
    monkeypatch.setattr(settings, "partner_secure_inbox_enabled", False)
    assert _redeem(client, _token(outbox)).status_code == 403


def test_every_appendix_a_switch_defaults_to_false():
    from app.core.config import Settings

    fields = Settings.model_fields
    for name in ("external_provider_outreach_enabled", "rentcast_outreach_enabled", "partner_onboarding_enabled",
                 "renter_prospect_disclosure_enabled", "partner_secure_inbox_enabled", "external_partner_fee_sharing_enabled"):
        assert fields[name].default is False, name


# -- provider stage (SS7) --------------------------------------------------------------------------

def test_provider_stage_is_derived_not_set():
    opp = ExternalOpportunity(external_opportunity_id="x", source_id="s", status="EXTERNAL_DISCOVERED",
                              verification_status="NOT_VERIFIED_BY_ZOIKO_ROOMS")
    assert ob.provider_stage(opp, None) == "INVITED"
    opp.status = "PROVIDER_ACCEPTED"
    assert ob.provider_stage(opp, None) == "CLAIMED"
    opp.verification_status = "VERIFICATION_IN_PROGRESS"
    assert ob.provider_stage(opp, None) == "AUTHORITY_REVIEW"
    opp.verification_status = "VERIFIED_AUTHORITY"
    assert ob.provider_stage(opp, None) == "VERIFIED"
    assert ob.provider_stage(opp, None, revoked=True) == "REVOKED"
