"""Introduction release gateway (ZR-SEARCH-003 T23-T33, T42)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models.external_release import (
    ExternalConversionCase, ProviderAgreement, RenterDisclosurePermission,
)
from app.models.external_search import ExternalOpportunity
from app.models.user_account import UserAccount
from app.services.introduction_release import ReleaseDenied, redeem_token, release_introduction

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731
OK = dict(market_approved=True, source_rights_valid=True, provider_verified_for_property=True)


@pytest.fixture
def parts(db_session):
    opp = ExternalOpportunity(
        market_code="GB", external_opportunity_id="opp-rel-1", source_id="s1",
        status="EXTERNAL_DISCOVERED", verification_status="NOT_VERIFIED_BY_ZOIKO_ROOMS",
    )
    user = UserAccount(email="renter-rel@example.test", hashed_password="x", full_name="Renter")
    db_session.add_all([opp, user])
    db_session.flush()
    case = ExternalConversionCase(opportunity_id=opp.id, market_code="GB", state="INTRODUCTION_AUTHORIZED")
    db_session.add(case)
    db_session.flush()
    agr = ProviderAgreement(
        case_id=case.id, provider_ref="prov-1", market_code="GB", terms_version="1",
        status="EXECUTED", signature_verified=True, executed_at=NOW(),
    )
    perm = RenterDisclosurePermission(
        case_id=case.id, renter_user_id=user.id, provider_ref="prov-1",
        purpose="introduction", field_set=["name", "email"],
    )
    db_session.add_all([agr, perm])
    db_session.flush()
    return db_session, case, agr, perm


def _release(parts, **over):
    db, case, agr, perm = parts
    args = dict(case=case, permission=perm, agreement=agr, requested_fields=["name"], **OK)
    args.update(over)
    return release_introduction(db, **args)


def test_all_gates_pass_releases_once(parts):  # T30
    res = _release(parts)
    assert res.fields_disclosed == ["name"] and res.token
    assert parts[1].state == "INTRODUCTION_RELEASED"


def test_token_is_single_use(parts):  # T32
    res = _release(parts)
    redeem_token(parts[0], res.token, recipient="prov-1")
    with pytest.raises(ReleaseDenied) as e:
        redeem_token(parts[0], res.token, recipient="prov-1")
    assert e.value.reasons == ["TOKEN_ALREADY_USED"]


def test_token_scoped_to_recipient_and_expires(parts):
    res = _release(parts)
    with pytest.raises(ReleaseDenied, match="RECIPIENT_MISMATCH"):
        redeem_token(parts[0], res.token, recipient="someone-else")
    with pytest.raises(ReleaseDenied, match="TOKEN_INVALID"):
        redeem_token(parts[0], "not-a-token", recipient="prov-1")


def test_expired_token_denied(parts):
    res = _release(parts)
    from app.models.external_release import IntroductionRelease
    parts[0].query(IntroductionRelease).one().expires_at = NOW() - timedelta(seconds=1)
    with pytest.raises(ReleaseDenied, match="TOKEN_EXPIRED"):
        redeem_token(parts[0], res.token, recipient="prov-1")


def test_unsigned_agreement_blocks(parts):  # T23
    parts[2].signature_verified = False
    with pytest.raises(ReleaseDenied, match="AGREEMENT_SIGNATURE_UNVERIFIED"):
        _release(parts)


def test_draft_or_expired_agreement_blocks(parts):  # T42
    parts[2].status = "DRAFT"
    with pytest.raises(ReleaseDenied, match="AGREEMENT_NOT_EXECUTED"):
        _release(parts)
    parts[2].status = "EXECUTED"
    parts[2].effective_until = NOW() - timedelta(days=1)
    with pytest.raises(ReleaseDenied, match="AGREEMENT_NOT_EXECUTED"):
        _release(parts)


def test_revoked_or_missing_renter_permission_blocks(parts):  # T28, T29
    parts[3].revoked_at = NOW()
    with pytest.raises(ReleaseDenied, match="RENTER_PERMISSION_MISSING"):
        _release(parts)


@pytest.mark.parametrize("over,code", [
    ({"market_approved": False}, "MARKET_NOT_APPROVED"),                      # T34
    ({"source_rights_valid": False}, "SOURCE_RIGHTS_INVALID"),                # T24
    ({"provider_verified_for_property": False}, "PROVIDER_NOT_VERIFIED"),     # T25/T26
    ({"sublet_permission_current": False}, "SUBLET_PERMISSION_REVOKED"),      # T27
    ({"provider_suspended": True}, "PROVIDER_SUSPENDED"),                     # T33
    ({"cross_region_transfer_approved": False}, "CROSS_REGION_TRANSFER_BLOCKED"),  # T43
])
def test_other_gates_block(parts, over, code):
    with pytest.raises(ReleaseDenied, match=code):
        _release(parts, **over)


def test_raw_id_document_never_releasable(parts):  # T31
    parts[3].field_set = ["name", "id_document"]
    with pytest.raises(ReleaseDenied, match="FORBIDDEN_FIELD"):
        _release(parts, requested_fields=["id_document"])


def test_fields_beyond_permission_denied(parts):
    with pytest.raises(ReleaseDenied, match="FIELD_NOT_PERMITTED"):
        _release(parts, requested_fields=["name", "phone"])


def test_case_not_authorized_blocks(parts):
    parts[1].state = "TERMS_ACCEPTED"
    with pytest.raises(ReleaseDenied, match="CASE_NOT_AUTHORIZED"):
        _release(parts)


def test_provider_mismatch_blocks(parts):  # T49 scope
    parts[3].provider_ref = "prov-2"
    with pytest.raises(ReleaseDenied, match="PROVIDER_MISMATCH"):
        _release(parts)
