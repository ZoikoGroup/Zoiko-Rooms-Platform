"""Conversion case state derived from existing outreach/verification records
(ZR-SEARCH-003 SS9; T22, T23, T24, T44)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.models.external_release import ExternalConversionCase
from app.models.external_search import ExternalOpportunity, ProviderOutreach
from app.services.external_case_sync import derive_target, ensure_case, sync_case
from app.services.source_rights_registry import registry
from tests.conftest import _make_user, auth_user_cookie

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


@pytest.fixture(autouse=True)
def _registry():
    registry._cache = {"s1": {"source_id": "s1", "tier": "B", "allow_fallback": True, "is_active": True,
                              "masking_permitted": True, "permitted_fields": ["approx_location"]}}
    yield
    registry._cache = None


@pytest.fixture
def opp(db_session):
    user = _make_user(db_session, email="sync-renter@example.test")
    o = ExternalOpportunity(market_code="GB", external_opportunity_id="opp-sync-1", source_id="s1",
                            status="EXTERNAL_DISCOVERED", verification_status="NOT_VERIFIED_BY_ZOIKO_ROOMS",
                            discovered_by_user_id=user.id)
    db_session.add(o)
    db_session.flush()
    o._user = user
    return o


def _outreach(db, opp, **kw):
    base = dict(opportunity_id=opp.id, requested_by_user_id=opp._user.id, channel="EMAIL", outreach_status="PENDING")
    po = ProviderOutreach(**{**base, **kw})
    db.add(po)
    db.flush()
    return po


def test_new_opportunity_starts_at_discovered_then_identifies_provider(db_session, opp):
    case = sync_case(db_session, opp)
    assert case.state == "DEDUPED"  # rights and dedupe pass; no provider identified yet
    opp.provider_name = "Acme Lettings"
    assert sync_case(db_session, opp, case).state == "PROVIDER_IDENTIFIED"


def test_walks_forward_with_evidence_and_stops_at_ceiling(db_session, opp):
    opp.provider_name = "Acme Lettings"
    case = sync_case(db_session, opp)
    _outreach(db_session, opp, outreach_status="SENT", outreach_sent_at=NOW(), provider_response="ACCEPTED",
              acceptance_terms_version="1", acceptance_model="CLAIM_AND_LIST", provider_contact_confirmed_at=NOW())
    assert sync_case(db_session, opp, case).state == "TERMS_ACCEPTED"
    # Verified provider but no executed agreement: cannot jump past TERMS_ACCEPTED.
    opp.verification_status = "VERIFIED_AUTHORITY"
    assert sync_case(db_session, opp, case).state == "TERMS_ACCEPTED"


def test_invited_but_unanswered_stops_at_invited(db_session, opp):
    opp.provider_name = "Acme"
    _outreach(db_session, opp, outreach_status="SENT", outreach_sent_at=NOW())
    assert sync_case(db_session, opp).state == "INVITED"


def test_decline_ends_case_and_never_reopens(db_session, opp):  # T22
    opp.provider_name = "Acme"
    case = sync_case(db_session, opp)
    _outreach(db_session, opp, outreach_status="SENT", outreach_sent_at=NOW(), provider_response="DECLINED")
    assert sync_case(db_session, opp, case).state == "DECLINED"
    _outreach(db_session, opp, outreach_status="SENT", outreach_sent_at=NOW(), provider_response="ACCEPTED")
    assert sync_case(db_session, opp, case).state == "DECLINED"


def test_source_takedown_ends_case(db_session, opp):  # T44
    case = sync_case(db_session, opp)
    registry._cache = {}  # source no longer allowed
    assert sync_case(db_session, opp, case).state == "SOURCE_BLOCKED"


def test_suppression_and_duplicate_are_terminal(db_session, opp):
    _outreach(db_session, opp, outreach_status="SUPPRESSED")
    assert derive_target(db_session, opp, ensure_case(db_session, opp)) == "SUPPRESSED"


def test_duplicate_of_internal_listing(db_session, opp):
    opp.is_duplicate_of_internal = True
    assert sync_case(db_session, opp).state == "DUPLICATE"


def test_never_moves_backward_or_undoes_a_release(db_session, opp):
    case = ensure_case(db_session, opp)
    case.state = "INTRODUCTION_RELEASED"
    registry._cache = {}
    assert sync_case(db_session, opp, case).state == "INTRODUCTION_RELEASED"
    registry._cache = {"s1": {"source_id": "s1", "tier": "B", "allow_fallback": True, "is_active": True,
                              "masking_permitted": True, "permitted_fields": ["approx_location"]}}
    case.state = "RENTER_PERMISSION_GRANTED"
    opp.provider_name = None  # evidence disappearing must not move the case backward
    assert sync_case(db_session, opp, case).state == "RENTER_PERMISSION_GRANTED"


def test_history_is_recorded(db_session, opp):
    opp.provider_name = "Acme"
    case = sync_case(db_session, opp)
    assert [h["to"] for h in case.state_history][-1] == case.state
    assert len(case.state_history) >= 2


# --- API --------------------------------------------------------------------


def test_open_case_endpoint_syncs_and_hides_other_users(client, db_session, opp):
    opp.provider_name = "Acme"
    db_session.flush()
    res = client.post("/api/users/external-release/cases", json={"opportunity_id": opp.id},
                      cookies=auth_user_cookie(opp._user))
    assert res.status_code == 200 and res.json()["state"] == "PROVIDER_IDENTIFIED"
    case_id = res.json()["case_id"]
    again = client.get(f"/api/users/external-release/cases/{case_id}", cookies=auth_user_cookie(opp._user))
    assert again.json()["case_id"] == case_id

    other = _make_user(db_session, email="not-owner@example.test")
    assert client.post("/api/users/external-release/cases", json={"opportunity_id": opp.id},
                       cookies=auth_user_cookie(other)).status_code == 404
    assert client.get(f"/api/users/external-release/cases/{case_id}",
                      cookies=auth_user_cookie(other)).status_code == 404
