"""ZR-EXT-OC-002 (Document 02), part 2: commercial state (SS8.1), template and privacy lint (Q35, Q36), the read-only
operations view and measures (SS12, SS14), and Legal's outreach-policy command."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models.external_release import ProviderAgreement, RenterDisclosurePermission
from app.models.external_search import ExternalCommercialPolicy, ExternalMarketLegalPack
from tests.conftest import _make_admin, auth_admin_cookie
from tests.test_external_oc_controls import (  # noqa: F401  (fixtures and helpers reused as-is)
    _decide, _lead, _ready, _release, _reset_registry, outbox, world, _env,
)

pytestmark = pytest.mark.usefixtures("external_activated")

NOW = datetime.now(timezone.utc)


# -- commercial state (SS8.1) ---------------------------------------------------------------------

def _policy(db, market="GB"):
    db.add(ExternalCommercialPolicy(
        market_code=market, model="FIXED_QUALIFIED_INTRODUCTION_FEE", provider_type="LANDLORD", fee_amount_minor=5000,
        currency="GBP", trigger_event="PROVIDER_ACCEPTED", legal_approval_ref="FOUNDER-2026-12", tax_rule_ref="TAX-1",
        contract_template_version="v1", effective_from=datetime(2020, 1, 1, tzinfo=timezone.utc), status="ACTIVE"))
    db.flush()


def _agreement(**kw):
    base = dict(case_id=1, provider_ref="prov-1", market_code="GB", terms_version="1", status="EXECUTED",
                signature_verified=True, signed_name="A Signer", executed_at=NOW - timedelta(days=1))
    base.update(kw)
    return ProviderAgreement(**base)


def test_commercial_state_is_disabled_until_the_environment_switch_and_a_policy_exist(db_session, monkeypatch):
    from app.services.commercial_state import DISABLED, commercial_state

    assert commercial_state(db_session, market="GB", agreement=_agreement(), verified_provider_ref="prov-1") == DISABLED
    monkeypatch.setattr(settings, "external_partner_fee_sharing_enabled", True)
    assert commercial_state(db_session, market="GB", agreement=_agreement(), verified_provider_ref="prov-1") == DISABLED


def test_commercial_state_climbs_one_step_at_a_time(db_session, monkeypatch):
    from app.services.commercial_state import (
        EFFECTIVE, EXECUTED, EXPIRED, MARKET_CLEARED, MODEL_APPROVED, commercial_state, may_introduce_as_fee_shared,
    )

    monkeypatch.setattr(settings, "external_partner_fee_sharing_enabled", True)
    _policy(db_session)

    def state(**kw):
        return commercial_state(db_session, market="GB", verified_provider_ref="prov-1", **{"agreement": _agreement(), **kw})

    assert state() == MODEL_APPROVED                                   # the pack does not allow fees yet
    db_session.query(ExternalMarketLegalPack).filter_by(market_code="GB").update({"referral_fees_enabled": True})
    assert state() == EFFECTIVE and may_introduce_as_fee_shared(EFFECTIVE)
    assert state(agreement=None) == MARKET_CLEARED
    assert state(agreement=_agreement(effective_until=NOW - timedelta(hours=1))) == EXPIRED          # Q23
    assert state(agreement=_agreement(executed_at=NOW + timedelta(days=3))) == EXECUTED              # not begun
    assert state(agreement=_agreement(status="TERMINATED")) == "REVOKED"
    assert not may_introduce_as_fee_shared(EXECUTED) and not may_introduce_as_fee_shared(MARKET_CLEARED)


def test_q21_an_agreement_signed_by_someone_other_than_the_verified_provider_is_not_effective(db_session, monkeypatch):
    from app.services.commercial_state import MARKET_CLEARED, commercial_state

    monkeypatch.setattr(settings, "external_partner_fee_sharing_enabled", True)
    _policy(db_session)
    db_session.query(ExternalMarketLegalPack).filter_by(market_code="GB").update({"referral_fees_enabled": True})
    assert commercial_state(db_session, market="GB", agreement=_agreement(provider_ref="someone-else"),
                            verified_provider_ref="prov-1") == MARKET_CLEARED
    assert commercial_state(db_session, market="GB", agreement=_agreement(signature_verified=False),
                            verified_provider_ref="prov-1") == MARKET_CLEARED


# -- template and privacy lint (Q35, Q36) -----------------------------------------------------------

def test_q36_every_outbound_provider_template_passes_the_lint():
    from app.services.outreach_lint import lint
    from app.services.outreach_templates import render_provider_outreach

    body = render_provider_outreach(
        provider_name="Acme Lettings", approx_location="Leeds",
        respond_url="https://example.test/provider/respond?token=abc123",
        renter_demand={"desired_area": "Leeds", "budget_band": "600-800"}, sender_entity="Zoiko Realty Group Inc.")
    assert lint(body, sender_entity="Zoiko Realty Group Inc.") == []


def test_q36_the_lint_fails_a_template_that_leaks_a_renter_or_tracks_clicks():
    from app.services.outreach_lint import lint

    leaked = "Hello. Renter Bea (bea@example.com, +1 212 555 1234) wants this. Opt out here. <img src='x'>"
    assert {"CONTAINS_EMAIL_ADDRESS", "CONTAINS_PHONE_NUMBER", "CONTAINS_TRACKER"} <= set(lint(leaked))
    assert "PERSONAL_DATA_IN_URL" in lint("opt out https://x.test/r?email=a&token=1")
    assert "NO_OPT_OUT" in lint("Hello there")


def test_q35_an_event_carrying_contact_data_is_refused_before_it_is_logged(db_session):
    from app.services.external_events import emit

    with pytest.raises(ValueError):
        emit(db_session, "introduction_released", trace_id="t", market="GB", actor="system",
             resource_type="case", resource_id="1", detail="fields=name;to=bea@example.com")
    with pytest.raises(ValueError):
        emit(db_session, "introduction_released", trace_id="t", market="GB", actor="system",
             resource_type="case", resource_id="1", detail="phone=+1 212 555 1234")


# -- operations view and measures (SS12, SS14) ----------------------------------------------------

def test_the_operations_view_is_read_only_and_reports_blocked_reasons_and_integrity(client, world, outbox, db_session):
    _decide(db_session, _lead(db_session, contact=None))                      # one unresolved decision
    pid = _ready(client, world)
    assert _release(client, world, pid, "ops-view-00001").status_code == 200
    admin = _make_admin(db_session, role="super_admin")
    ck = auth_admin_cookie(admin)
    res = client.get("/api/admin/external-search/operations-queue", cookies=ck)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["unauthorized_disclosures"] == 0 and body["duplicate_active_introductions"] == 0
    assert body["contact_decisions"].get("CONTACT_UNRESOLVED") == 1 and body["blocked_reasons"]["NO_CONTACT_ON_FILE"] == 1
    assert body["receipts_by_state"] == {"DELIVERED": 1}
    for method in ("post", "put", "patch", "delete"):                         # no way to override a decision from here
        assert getattr(client, method)("/api/admin/external-search/operations-queue", cookies=ck).status_code in (404, 405)


def test_a_release_whose_permission_names_another_provider_counts_as_unauthorized(client, world, outbox, db_session):
    from app.services.oc_metrics import metrics

    pid = _ready(client, world)
    assert _release(client, world, pid, "unauth-check-001").status_code == 200
    assert metrics(db_session)["unauthorized_disclosures"] == 0
    db_session.get(RenterDisclosurePermission, pid).provider_ref = "prov-other"
    db_session.flush()
    assert metrics(db_session)["unauthorized_disclosures"] == 1


# -- Legal's outreach policy via the setup command -------------------------------------------------

def test_setting_the_outreach_policy_needs_a_lawful_basis_and_an_https_notice(db_session):
    from app.services import external_setup as setup

    with pytest.raises(ValueError):
        setup.set_outreach_policy(db_session, "GB", lawful_basis_note="", privacy_notice_url="https://x.test/p", approved_by="legal")
    with pytest.raises(ValueError):
        setup.set_outreach_policy(db_session, "GB", lawful_basis_note="LI", privacy_notice_url="http://x.test/p", approved_by="legal")
    pack = setup.set_outreach_policy(db_session, "GB", lawful_basis_note="Legitimate interest (B2B)",
                                     privacy_notice_url="https://x.test/p", approved_by="legal")
    assert pack.allow_individual_outreach is False and pack.lawful_basis_note.startswith("Legitimate")
    later = setup.enable_market(db_session, "GB", approved_by="legal")        # a new pack version keeps Legal's decision
    assert later.lawful_basis_note == pack.lawful_basis_note and later.allow_individual_outreach is False
