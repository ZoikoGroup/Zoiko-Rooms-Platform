"""Event taxonomy guard (ZR-SEARCH-003 SS21)."""

import pytest

from app.models.audit import AuditEvent
from app.services.external_events import EVENTS, POLICY_VERSION, emit


def _emit(db, name="introduction_released", **kw):
    args = dict(trace_id="t-1", market="GB", actor="renter", resource_type="case", resource_id="1")
    emit(db, name, **{**args, **kw})


def test_event_carries_trace_market_policy_actor(db_session):
    _emit(db_session)
    row = db_session.query(AuditEvent).filter_by(action="external.introduction_released").one()
    for part in ("trace=t-1", "market=GB", f"policy={POLICY_VERSION}", "actor=renter"):
        assert part in row.reason


def test_unknown_event_or_actor_is_refused(db_session):
    with pytest.raises(ValueError):
        _emit(db_session, name="made_up_event")
    with pytest.raises(ValueError):
        _emit(db_session, actor="admin")


@pytest.mark.parametrize("detail", ["a@b.com", "call +44 7700 900123"])
def test_contact_data_never_enters_an_event(db_session, detail):
    with pytest.raises(ValueError):
        _emit(db_session, detail=detail)


def test_spec_taxonomy_is_all_present():
    spec = {"search_started", "internal_search_completed", "internal_zero_confirmed",
            "external_discovery_requested", "source_access_denied", "external_candidate_found",
            "candidate_deduped", "provider_outreach_authorized", "invitation_sent", "invitation_declined",
            "agreement_executed", "provider_verified", "renter_permission_granted",
            "introduction_release_denied", "introduction_released", "source_takedown_completed"}
    assert spec <= EVENTS
