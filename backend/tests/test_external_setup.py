"""Operator setup for external sources: explicit, idempotent, never enables fees."""

from __future__ import annotations

import pytest

from app.models.external_search import ExternalMarketLegalPack, SourceRightRegistry
from app.services import external_setup as setup
from app.services.feature_flags import is_enabled
from app.services.market_legal_pack import external_search_allowed, referral_fees_allowed
from app.services.source_rights_registry import _map_db_row, registry

WHO = "tester"


def _load_registry_from(db):
    """Stand in for the registry's own DB load, using the test database (the real
    one is never read): ACTIVE rows mapped exactly as production maps them."""
    registry._cache = {r.source_id: _map_db_row(r) for r in db.query(SourceRightRegistry).filter_by(status="ACTIVE")}


@pytest.fixture(autouse=True)
def _reset():
    registry._cache = None
    yield
    registry._cache = None


def test_ensure_registers_known_sources_unapproved_and_is_idempotent(db_session):
    first = setup.ensure_sources(db_session)
    assert set(first) == set(setup.KNOWN_SOURCES)
    assert setup.ensure_sources(db_session) == []
    for row in db_session.query(SourceRightRegistry):
        assert row.status == "REVIEW" and not row.legal_approved and not row.security_approved
        assert not row.display_permitted


def test_enable_source_activates_it_with_card_fields(db_session):
    setup.ensure_sources(db_session)
    row = setup.enable_source(db_session, "rentcast", approved_by=WHO)
    assert row.status == "ACTIVE" and row.legal_approved and row.security_approved and row.display_permitted
    assert set(row.permitted_fields) == {"approx_location", "advertised_price", "room_type"}
    _load_registry_from(db_session)
    assert registry.is_fallback_allowed("rentcast") and registry.is_displayable("rentcast")


def test_domain_defaults_to_internal_only_display(db_session):
    setup.ensure_sources(db_session)
    row = setup.enable_source(db_session, "domain_au", approved_by=WHO)  # attribution terms
    assert row.status == "ACTIVE" and not row.display_permitted and row.permitted_fields == []


def test_enable_unknown_source_is_refused(db_session):
    with pytest.raises(ValueError):
        setup.enable_source(db_session, "made_up", approved_by=WHO)


def test_add_site_normalises_the_domain_and_validates(db_session):
    row = setup.add_site(db_session, "https://Agency.Example.co.uk/", ["gb"], approved_by=WHO)
    assert row.site_domain == "agency.example.co.uk" and row.territories == ["GB"]
    assert row.acquisition_mode == "PUBLIC_FETCH" and row.status == "ACTIVE"
    for bad in ("", "no-dot", "has space.com", "a.com/path"):
        with pytest.raises(ValueError):
            setup.add_site(db_session, bad, ["GB"], approved_by=WHO)


def test_enable_market_makes_search_allowed_but_never_fees(db_session):
    assert not external_search_allowed(db_session, "GB", public_visitor=True)
    pack = setup.enable_market(db_session, "gb", approved_by=WHO)
    assert pack.version == 1 and pack.status == "ACTIVE"
    assert external_search_allowed(db_session, "GB", public_visitor=True)
    assert not referral_fees_allowed(db_session, "GB")  # stays off


def test_enable_market_again_keeps_exactly_one_active_pack(db_session):
    setup.enable_market(db_session, "GB", approved_by=WHO)
    second = setup.enable_market(db_session, "GB", approved_by=WHO)
    active = db_session.query(ExternalMarketLegalPack).filter_by(market_code="GB", status="ACTIVE").all()
    assert [p.version for p in active] == [2] and second.version == 2


def test_enable_flags_turns_on_discovery_but_never_billing(db_session):
    setup.enable_flags(db_session, approved_by=WHO)
    for name in setup.ENABLE_FLAGS:
        assert is_enabled(db_session, name)
    assert not is_enabled(db_session, "external.referral_billing")
    assert "external.referral_billing" not in setup.ENABLE_FLAGS


def test_status_reports_keys_as_set_or_not_never_their_values(db_session, monkeypatch):
    from app.core.config import settings
    setup.ensure_sources(db_session)
    monkeypatch.setattr(settings, "rentcast_api_key", "super-secret-value")
    out = setup.status(db_session)
    tf = next(s for s in out["sources"] if s["source_id"] == "rentcast")
    assert tf["key_set"] is True
    assert "super-secret-value" not in str(out)
    assert out["flags"]["external.referral_billing"] is False


def test_whole_setup_makes_the_website_search_return_a_card(client, db_session, monkeypatch):
    """End to end: with only the setup commands and a provider key, an unmatched
    website search shows a masked, unverified external card with a handle."""
    from app.core.config import settings
    from app.services import external_providers as ep

    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)  # ZR-EXT-DQ-001 kill switch

    class FakeRentCast:
        source_id, countries, url = "rentcast", frozenset({"US"}), "https://api.rentcast.io/v1/listings"

        def configured(self):
            return True

        def search(self, client, *, city, limit):
            return [ep.ExternalCandidate(source_id="rentcast", external_id="rc-1", city=city, country="US",
                                         room_type="PRIVATE_ROOM", bedrooms=1, advertised_price_minor=120000,
                                         currency="USD", price_period="MONTH", provider_contact="agent@acme.test")]

    monkeypatch.setitem(ep.PROVIDERS, "rentcast", FakeRentCast())
    monkeypatch.setattr(settings, "public_room_search_rate_limit_max", 1000)
    ep.clear_cache()
    setup.ensure_sources(db_session)
    setup.enable_source(db_session, "rentcast", approved_by=WHO)
    setup.enable_market(db_session, "US", approved_by=WHO)
    setup.enable_flags(db_session, approved_by=WHO)
    _load_registry_from(db_session)

    body = client.post("/api/public/rooms/search", json={"city": "Austin", "country": "US"}).json()
    assert body["state"] == "EXTERNAL_DISCOVERED" and body["message_code"] == "ZR-EXT-003"
    card = body["external_matches"][0]
    assert card["verification_status"] == "NOT_VERIFIED_BY_ZOIKO_ROOMS" and card["rent_monthly"] == 1200
    assert len(body["external_handles"]) == 1
    assert "agent@acme.test" not in str(body)  # the provider's contact never reaches the page


# --- Schedule A from Legal ---------------------------------------------------------

from app.services.provider_agreement_text import SCHEDULE_REQUIRED  # noqa: E402

FULL_SCHEDULE = {k: f"Approved value for {k}" for k in SCHEDULE_REQUIRED}


def test_schedule_needs_an_active_pack_first(db_session):
    with pytest.raises(ValueError, match="enable-market"):
        setup.set_schedule(db_session, "GB", FULL_SCHEDULE, approved_by=WHO)


def test_schedule_is_loaded_for_the_active_pack(db_session):
    setup.enable_market(db_session, "GB", approved_by=WHO)
    pack = setup.set_schedule(db_session, "gb", FULL_SCHEDULE, approved_by=WHO)
    assert pack.agreement_schedule == FULL_SCHEDULE
    assert setup.status(db_session)["markets"][0]["schedule_a_missing"] == []


@pytest.mark.parametrize("bad", [{}, {**FULL_SCHEDULE, "governing_law": "[Governing law]"},
                                 {**FULL_SCHEDULE, "dispute_route": "  "},
                                 {k: v for k, v in FULL_SCHEDULE.items() if k != "approval_evidence"}])
def test_incomplete_or_placeholder_schedule_is_refused(db_session, bad):
    setup.enable_market(db_session, "GB", approved_by=WHO)
    with pytest.raises(ValueError, match="incomplete"):
        setup.set_schedule(db_session, "GB", bad, approved_by=WHO)
    assert db_session.query(ExternalMarketLegalPack).one().agreement_schedule is None


def test_a_new_pack_version_keeps_the_schedule(db_session):
    setup.enable_market(db_session, "GB", approved_by=WHO)
    setup.set_schedule(db_session, "GB", FULL_SCHEDULE, approved_by=WHO)
    second = setup.enable_market(db_session, "GB", approved_by=WHO)
    assert second.version == 2 and second.agreement_schedule == FULL_SCHEDULE


def test_status_lists_what_legal_still_owes(db_session):
    setup.enable_market(db_session, "US", approved_by=WHO)
    assert setup.status(db_session)["markets"][0]["schedule_a_missing"] == list(SCHEDULE_REQUIRED)


def test_the_example_file_shows_every_field_and_is_not_usable_as_is(db_session):
    import json
    import pathlib
    path = pathlib.Path(__file__).resolve().parents[2] / "docs" / "legal" / "provider-agreement-schedule-a.example.json"
    example = json.loads(path.read_text(encoding="utf-8"))
    assert set(example) == set(SCHEDULE_REQUIRED)
    setup.enable_market(db_session, "GB", approved_by=WHO)
    with pytest.raises(ValueError, match="incomplete"):
        setup.set_schedule(db_session, "GB", example, approved_by=WHO)


def test_search_only_flags_leave_provider_outreach_off(db_session):
    names = setup.enable_flags(db_session, approved_by=WHO, search_only=True)
    assert set(names) == {"external.search_fallback", "external.public_search_fallback"}
    assert is_enabled(db_session, "external.search_fallback") and is_enabled(db_session, "external.public_search_fallback")
    assert not is_enabled(db_session, "external.provider_outreach")  # so no provider is ever emailed


# --- live check (one request, never shows the key) ------------------------------


def _fake_provider(monkeypatch, *, configured=True, result=None, error=None):
    from app.services import external_providers as ep

    class Fake:
        source_id, countries, url = "rentcast", frozenset({"US"}), "https://api.example.test"

        def configured(self):
            return configured

        def search(self, client, *, city, limit):
            if error:
                raise error
            return result or []

    monkeypatch.setitem(ep.PROVIDERS, "rentcast", Fake())


def test_check_reports_a_missing_key(monkeypatch):
    _fake_provider(monkeypatch, configured=False)
    out = setup.check_source("rentcast")
    assert out["ok"] is False and "no API key" in out["reason"]


def test_check_reports_the_providers_refusal_in_plain_words(monkeypatch):
    import httpx
    req = httpx.Request("GET", "https://api.example.test")
    resp = httpx.Response(403, text='{"error":"billing/subscription-inactive"}', request=req)
    _fake_provider(monkeypatch, error=httpx.HTTPStatusError("x", request=req, response=resp))
    out = setup.check_source("rentcast")
    assert out["ok"] is False and out["http_status"] == 403 and "subscription-inactive" in out["reason"]


def test_check_reports_success_and_network_errors(monkeypatch):
    import httpx
    _fake_provider(monkeypatch, result=[object()])
    assert setup.check_source("rentcast", "Austin") == {"source": "rentcast", "ok": True, "city": "Austin", "listings_returned": 1}
    _fake_provider(monkeypatch, error=httpx.ConnectError("down"))
    assert "network error" in setup.check_source("rentcast")["reason"]


def test_check_never_returns_the_key(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "rentcast_api_key", "SECRET-KEY-VALUE-123")
    _fake_provider(monkeypatch, result=[])
    assert "SECRET-KEY-VALUE-123" not in str(setup.check_source("rentcast"))


def test_check_refuses_a_source_without_a_live_adapter():
    with pytest.raises(ValueError, match="no live adapter"):
        setup.check_source("made_up")


# -- deploy-sync (run by every deploy) ----------------------------------------------------------------------------

_EVIDENCE = dict(rentcast_api_key="k")


def _env(monkeypatch, **values):
    from app.core.config import settings
    monkeypatch.setattr(settings, "environment", "production")  # the go-live evidence check is enforced
    for key, value in values.items():
        monkeypatch.setattr(settings, key, value)


def _flag_rows(db):
    from app.models.feature_flag import FeatureFlag
    return {f.name: f.value for f in db.query(FeatureFlag).filter(FeatureFlag.name.like("external.%"))}


def test_deploy_sync_leaves_rentcast_off_without_an_api_key(db_session, monkeypatch):
    _env(monkeypatch, rentcast_api_key="")
    notes = setup.deploy_sync(db_session, approved_by=WHO)
    row = db_session.query(SourceRightRegistry).filter_by(source_id="rentcast").one()
    assert row.status == "REVIEW" and not row.legal_approved
    assert any("RENTCAST_API_KEY" in n for n in notes)
    assert db_session.query(ExternalMarketLegalPack).count() == 0 and _flag_rows(db_session) == {}


def test_deploy_sync_enables_rentcast_and_search_flags_but_never_a_market(db_session, monkeypatch):
    from app.services.source_licence import golive_gaps
    _env(monkeypatch, **_EVIDENCE)
    notes = setup.deploy_sync(db_session, approved_by=WHO)
    row = db_session.query(SourceRightRegistry).filter_by(source_id="rentcast").one()
    assert row.status == "ACTIVE" and row.display_permitted and golive_gaps(row) == []
    assert row.licence_id and row.allow_query and row.allow_cache and row.live_verified_at is not None
    assert row.max_acceptable_age_seconds >= 86400
    assert db_session.query(ExternalMarketLegalPack).count() == 0  # markets are switched on by hand
    assert any("enable-market US" in n for n in notes)
    flags = _flag_rows(db_session)
    assert flags == {"external.search_fallback": True, "external.public_search_fallback": True}
    assert "external.provider_outreach" not in flags  # a deploy never turns owner outreach on


def test_deploy_sync_is_idempotent_and_keeps_manual_choices(db_session, monkeypatch):
    from app.models.feature_flag import FeatureFlag
    _env(monkeypatch, **_EVIDENCE)
    setup.deploy_sync(db_session, approved_by=WHO)
    setup.enable_market(db_session, "US", approved_by=WHO)
    db_session.query(FeatureFlag).filter_by(name="external.public_search_fallback").one().value = False
    notes = setup.deploy_sync(db_session, approved_by=WHO)
    assert db_session.query(ExternalMarketLegalPack).filter_by(market_code="US").count() == 1  # pack left as it is
    assert not any("enable-market" in n for n in notes)
    assert _flag_rows(db_session)["external.public_search_fallback"] is False  # switched off stays off


def test_deploy_sync_never_overrides_a_kill_switch_or_suspension(db_session, monkeypatch):
    _env(monkeypatch, **_EVIDENCE)
    setup.ensure_sources(db_session)
    setup.set_kill_switch(db_session, "rentcast", on=True, approved_by=WHO)
    setup.deploy_sync(db_session, approved_by=WHO)
    row = db_session.query(SourceRightRegistry).filter_by(source_id="rentcast").one()
    assert row.status == "REVIEW" and row.kill_switch
