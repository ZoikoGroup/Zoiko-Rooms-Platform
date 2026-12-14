"""ZR-SEARCH-003 conversion state machine, release gates and anonymized
invitation payload (T20-T33, T41-T42). Pure rules, no database."""

from __future__ import annotations

import pytest

from app.services.external_conversion import (
    STATES, TERMINALS, ReleaseFacts, TransitionError, can_transition, release_blockers, transition,
)
from app.services.provider_invitation_payload import (
    PayloadRejected, build_payload, budget_band, validate_payload,
)

GOOD = dict(
    market_approved=True, source_rights_valid=True, agreement_executed_effective=True,
    agreement_signature_verified=True, provider_verified_for_property=True,
    renter_permission_granted=True, state="INTRODUCTION_AUTHORIZED",
)


# --- state machine ----------------------------------------------------------


def test_full_forward_chain_is_allowed_one_step_at_a_time():
    for a, b in zip(STATES, STATES[1:]):
        assert transition(a, b) == b


def test_cannot_skip_states():
    assert not can_transition("DISCOVERED", "INVITED")
    with pytest.raises(TransitionError):
        transition("TERMS_ACCEPTED", "INTRODUCTION_RELEASED")  # shortcut to release (T23/T28)


def test_cannot_go_backwards_and_terminals_are_final():
    assert not can_transition("INVITED", "DISCOVERED")
    for t in TERMINALS:
        assert not can_transition(t, "DISCOVERED")
        assert not can_transition(t, "CLOSED")


def test_any_live_state_can_reach_a_terminal_and_replays_are_idempotent():
    assert transition("INVITED", "DECLINED") == "DECLINED"
    assert transition("INVITED", "INVITED") == "INVITED"  # T41 idempotent retry


def test_unknown_states_refused():
    with pytest.raises(TransitionError):
        transition("DISCOVERED", "MADE_UP")


# --- release gates ----------------------------------------------------------


def test_all_gates_green_releases():
    assert release_blockers(ReleaseFacts(**GOOD)) == []


@pytest.mark.parametrize("override,code", [
    ({"agreement_executed_effective": False}, "AGREEMENT_NOT_EXECUTED"),            # T23, T42
    ({"agreement_signature_verified": False}, "AGREEMENT_SIGNATURE_UNVERIFIED"),
    ({"source_rights_valid": False}, "SOURCE_RIGHTS_INVALID"),                      # T24
    ({"provider_verified_for_property": False}, "PROVIDER_NOT_VERIFIED"),           # T25, T26
    ({"sublet_permission_current": False}, "SUBLET_PERMISSION_REVOKED"),            # T27
    ({"renter_permission_granted": False}, "RENTER_PERMISSION_MISSING"),            # T28
    ({"renter_permission_revoked": True}, "RENTER_PERMISSION_MISSING"),             # T29
    ({"provider_suspended": True}, "PROVIDER_SUSPENDED"),                           # T33
    ({"market_approved": False}, "MARKET_NOT_APPROVED"),                            # T34
    ({"cross_region_transfer_approved": False}, "CROSS_REGION_TRANSFER_BLOCKED"),   # T43
    ({"fraud_flag": True}, "FRAUD_FLAG"),
    ({"suppressed_or_revoked": True}, "SUPPRESSED_OR_REVOKED"),
    ({"state": "TERMS_ACCEPTED"}, "CASE_NOT_AUTHORIZED"),
])
def test_each_failed_gate_blocks_release(override, code):
    assert code in release_blockers(ReleaseFacts(**{**GOOD, **override}))


def test_default_facts_fail_closed():
    assert len(release_blockers(ReleaseFacts())) >= 6


# --- anonymized invitation --------------------------------------------------


def _payload(**kw):
    base = dict(area="Chorlton", monthly_budget=875, move_in_iso="2027-01-15",
                room_type="PRIVATE", invitation_code="ZINV-1", cohort_size=12)
    return build_payload(**{**base, **kw})


def test_payload_is_bucketed_and_closed():
    p = _payload()
    assert p["budget_band"] == "800-900" and p["move_in_month"] == "2027-01"
    assert set(p) == {"area", "budget_band", "move_in_month", "room_type", "invitation_code"}
    assert budget_band(0) == "0-100"


@pytest.mark.parametrize("extra", ["renter_phone", "renter_email", "renter_name", "ip", "chat"])
def test_payload_rejects_unlisted_fields(extra):  # T20
    p = _payload()
    p[extra] = "x"
    with pytest.raises(PayloadRejected):
        validate_payload(p)


@pytest.mark.parametrize("bad", ["a@b.com", "call +44 7700 900123", "https://x.test/y"])
def test_payload_rejects_contact_data_in_values(bad):
    p = _payload()
    p["area"] = bad
    with pytest.raises(PayloadRejected):
        validate_payload(p)


def test_unique_demand_is_suppressed():  # T21
    with pytest.raises(PayloadRejected, match="DEMAND_TOO_UNIQUE"):
        _payload(cohort_size=1)
