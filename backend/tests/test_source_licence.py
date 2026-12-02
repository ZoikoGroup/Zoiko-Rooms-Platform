"""Source licence rules and go-live evidence (ZR-EXT-API-001 SR-06, SR-07, SR-19..21, SS14)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models.external_search import SourceRightRegistry
from app.services import external_setup as setup
from app.services.source_licence import (
    CACHE, CATALOG, CONTACT_OUTREACH, DISPLAY, QUERY, evaluate_use, golive_gaps,
)
from app.services.source_rights_registry import _map_db_row, registry

NOW = datetime(2026, 11, 26, tzinfo=timezone.utc)
WHO = "tester"


def _rule(**kw):
    base = {"source_id": "rentcast", "is_active": True, "allow_direct_contact": True}
    base.update(kw)
    return base


@pytest.fixture(autouse=True)
def _reset():
    registry._cache = None
    yield
    registry._cache = None


def test_clean_source_is_allowed_for_every_purpose():
    for purpose in (QUERY, DISPLAY, CACHE, CONTACT_OUTREACH):
        assert evaluate_use(_rule(), purpose=purpose, now=NOW) == []


def test_expired_or_future_licence_blocks_everything():
    assert "LICENCE_EXPIRED" in evaluate_use(_rule(licence_expires_at=NOW - timedelta(days=1)), purpose=QUERY, now=NOW)
    assert "LICENCE_NOT_EFFECTIVE" in evaluate_use(_rule(licence_effective_from=NOW + timedelta(days=1)), purpose=QUERY, now=NOW)
    naive_past = (NOW - timedelta(days=2)).replace(tzinfo=None)
    assert "LICENCE_EXPIRED" in evaluate_use(_rule(licence_expires_at=naive_past), purpose=QUERY, now=NOW)  # DB values may be naive
    assert evaluate_use(_rule(licence_expires_at=NOW + timedelta(days=30)), purpose=QUERY, now=NOW) == []


def test_kill_switch_and_inactive_block():
    assert "KILL_SWITCH" in evaluate_use(_rule(kill_switch=True), purpose=QUERY, now=NOW)
    assert "SOURCE_NOT_ACTIVE" in evaluate_use(_rule(is_active=False), purpose=QUERY, now=NOW)
    assert evaluate_use(None, purpose=QUERY, now=NOW) == ["SOURCE_NOT_ACTIVE"]


def test_read_rights_are_not_contact_rights():            # SR-07
    rule = _rule(allow_direct_contact=False)
    assert evaluate_use(rule, purpose=QUERY, now=NOW) == []
    assert evaluate_use(rule, purpose=CONTACT_OUTREACH, now=NOW) == ["OUTREACH_NOT_ALLOWED"]


def test_explicit_no_blocks_but_unassessed_does_not():
    assert "QUERY_NOT_ALLOWED" in evaluate_use(_rule(allow_query=False), purpose=QUERY, now=NOW)
    assert evaluate_use(_rule(allow_query=None, allow_cache=None), purpose=CACHE, now=NOW) == []
    assert evaluate_use(_rule(allow_cache=False), purpose=CACHE, now=NOW) == ["CACHE_NOT_ALLOWED"]


def test_geography_limit():
    rule = _rule(geography_limit=["US"])
    assert evaluate_use(rule, purpose=QUERY, market="US", now=NOW) == []
    assert evaluate_use(rule, purpose=QUERY, market="GB", now=NOW) == ["OUTSIDE_GEOGRAPHY"]


def test_upload_only_interfaces_are_never_search_sources():   # SR-19
    for sid in ("rightmove", "housinganywhere"):
        assert "UNSUPPORTED_ADAPTER_KIND" in evaluate_use(_rule(source_id=sid), purpose=QUERY, now=NOW)
    assert "UNSUPPORTED_ADAPTER_KIND" in evaluate_use(_rule(adapter_kind="UPLOAD_ONLY"), purpose=QUERY, now=NOW)


def test_trade_me_stays_off_without_a_written_exception():   # SR-20
    assert "CONTRACT_REQUIRED" in evaluate_use(_rule(source_id="trademe_nz"), purpose=QUERY, now=NOW)
    assert evaluate_use(_rule(source_id="trademe_nz", contract_ref="TM-2026-17"), purpose=QUERY, now=NOW) == []


def test_source_needing_a_backlink_cannot_be_shown_as_a_masked_card():   # SR-21
    assert evaluate_use(_rule(backlink_requirement="link to original"), purpose=DISPLAY, now=NOW) == ["BACKLINK_INCOMPATIBLE"]
    assert evaluate_use(_rule(backlink_requirement="link to original"), purpose=QUERY, now=NOW) == []


def test_unknown_purpose_is_a_programming_error():
    with pytest.raises(ValueError):
        evaluate_use(_rule(), purpose="RESELL")


def test_catalog_marks_the_sources_from_the_spec():
    assert CATALOG["rightmove"].kind == "UPLOAD_ONLY"
    assert CATALOG["trademe_nz"].needs_contract and not CATALOG["rentcast"].needs_contract
    assert set(CATALOG) >= {"rentcast", "street_co_uk", "idealista", "crea_ddf", "domain_au", "rea_au", "trademe_nz", "mls_grid"}


# --- setup and go-live ----------------------------------------------------------------


def test_catalog_registration_approves_nothing_and_blocks_upload_only(db_session):
    made = setup.ensure_catalog_sources(db_session)
    assert "rightmove" in made and "trademe_nz" in made
    assert setup.ensure_catalog_sources(db_session) == []
    rows = {r.source_id: r for r in db_session.query(SourceRightRegistry)}
    assert rows["rightmove"].status == "BLOCKED" and rows["rightmove"].acquisition_mode == "BLOCKED"
    assert rows["trademe_nz"].status == "REVIEW" and not rows["trademe_nz"].legal_approved
    assert rows["street_co_uk"].acquisition_mode == "PARTNER_FEED"


def test_enable_refuses_upload_only_contract_less_and_adapterless_sources(db_session):
    setup.ensure_catalog_sources(db_session)
    with pytest.raises(ValueError, match="upload-only"):
        setup.enable_source(db_session, "rightmove", approved_by=WHO)
    with pytest.raises(ValueError, match="written agreement"):
        setup.enable_source(db_session, "trademe_nz", approved_by=WHO)
    setup.set_licence(db_session, "idealista", approved_by=WHO, contract_ref="ID-1")
    with pytest.raises(ValueError, match="no tested adapter"):
        setup.enable_source(db_session, "idealista", approved_by=WHO)   # a contract alone is not an adapter


def test_partner_feed_source_can_be_enabled_once_it_has_its_contract(db_session):
    setup.ensure_catalog_sources(db_session)
    with pytest.raises(ValueError, match="written agreement"):
        setup.enable_source(db_session, "street_co_uk", approved_by=WHO)
    setup.set_licence(db_session, "street_co_uk", approved_by=WHO, licence_id="STREET-AGENCY-9")
    row = setup.enable_source(db_session, "street_co_uk", approved_by=WHO)
    assert row.status == "ACTIVE" and row.legal_approved_at and row.security_approved_at


def test_production_requires_every_piece_of_evidence(db_session, monkeypatch):
    setup.ensure_sources(db_session)
    monkeypatch.setattr(type(settings), "is_production", property(lambda self: True))
    with pytest.raises(ValueError, match="missing go-live evidence"):
        setup.enable_source(db_session, "rentcast", approved_by=WHO)
    now = datetime.now(timezone.utc)
    setup.set_licence(
        db_session, "rentcast", approved_by=WHO, licence_id="RC-1", effective_from=now - timedelta(days=1),
        allow_query=True, allow_cache=True, includes_room_unit_records=False, retention_days=30,
        max_acceptable_age_seconds=86400,
    )
    row = db_session.query(SourceRightRegistry).filter_by(source_id="rentcast").one()
    row.legal_approved_at = row.security_approved_at = now
    assert golive_gaps(row) == ["live_verified_at (a real, non-fixture response)"]   # a 200 with a key is not enough
    setup.mark_live_verified(db_session, "rentcast", approved_by=WHO)
    assert golive_gaps(row) == []
    assert setup.enable_source(db_session, "rentcast", approved_by=WHO).status == "ACTIVE"


def test_set_licence_validates_and_only_changes_what_is_given(db_session):
    setup.ensure_sources(db_session)
    setup.set_licence(db_session, "rentcast", approved_by=WHO, licence_id="A", allow_cache=True)
    setup.set_licence(db_session, "rentcast", approved_by=WHO, retention_days=14)
    row = db_session.query(SourceRightRegistry).filter_by(source_id="rentcast").one()
    assert (row.licence_id, row.allow_cache, row.retention_days) == ("A", True, 14)
    with pytest.raises(ValueError):
        setup.set_licence(db_session, "rentcast", approved_by=WHO, retention_days=0)
    with pytest.raises(ValueError):
        setup.set_licence(db_session, "nope", approved_by=WHO, licence_id="x")


def test_kill_switch_is_visible_to_the_mapped_rule(db_session):
    setup.ensure_sources(db_session)
    setup.enable_source(db_session, "rentcast", approved_by=WHO)
    setup.set_kill_switch(db_session, "rentcast", on=True, approved_by=WHO)
    row = db_session.query(SourceRightRegistry).filter_by(source_id="rentcast").one()
    assert "KILL_SWITCH" in evaluate_use(_map_db_row(row), purpose=QUERY)
    setup.set_kill_switch(db_session, "rentcast", on=False, approved_by=WHO)
    assert evaluate_use(_map_db_row(row), purpose=QUERY) == []
