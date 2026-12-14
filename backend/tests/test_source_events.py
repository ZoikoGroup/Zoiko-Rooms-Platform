"""Signed source events, feed canonicalisation, reconcile and retention
(ZR-EXT-API-001 SR-05, SR-09, SR-10, SR-11, SR-22, SR-23)."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from app.models.external_release import ExternalConversionCase, IntroductionRelease
from app.models.external_search import (
    ExternalOpportunity, ProviderOutreach, SourceEventReceipt, SourceRightRegistry,
)
from app.services import esign_webhook
from app.services.external_providers import RentCastProvider
from app.services.partner_feeds import partner_feed_adapter
from app.services.source_reconcile import ReconcileRefused, purge_expired, reconcile
from tests.conftest import _make_user

SECRET = "feed-secret"
ENV = "PF1_WEBHOOK_SECRET"
FIELDS = ["provider_name", "approx_location", "price_minor", "currency", "room_type", "exact_address", "provider_contact"]


def _src(db, source_id="pf1", **kw):
    base = dict(source_id=source_id, source_name_internal=source_id, territories=["GB"], acquisition_mode="PARTNER_FEED",
                legal_approved=True, security_approved=True, status="ACTIVE", display_permitted=True,
                masking_permitted=True, permitted_fields=FIELDS, contact_extraction_permitted=True,
                includes_room_unit_records=True, webhook_secret_env=ENV)
    base.update(kw)
    row = SourceRightRegistry(**base)
    db.add(row)
    db.commit()  # the route rolls back on rejection, so the setup must be committed
    return row


def _item(ext="E1", **kw):
    base = {"external_id": ext, "provider_name": "Acme Lets", "approx_location": "Leeds", "price_minor": 45000,
            "currency": "GBP", "room_type": "Double room", "exact_address": "12 High Street, Leeds"}
    base.update(kw)
    return base


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv(ENV, SECRET)


# --- canonical fields, fixtures, duplicates ----------------------------------------


def test_ingest_stamps_the_canonical_fields(db_session):
    _src(db_session)
    [opp] = partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item(inventory_scope="BED_SPACE")])
    assert opp.inventory_scope == "BED_SPACE" and opp.source_listing_id == "E1"
    assert opp.listing_status == "ACTIVE" and opp.room_availability == "UNCONFIRMED"
    assert opp.source_last_seen_at is not None and opp.canonical_key
    assert opp.provenance[0]["source_id"] == "pf1"


def test_a_whole_unit_is_classified_not_counted_as_rooms(db_session):
    _src(db_session)
    [opp] = partner_feed_adapter.ingest_feed(db_session, source_id="pf1",
                                             items=[_item(room_type="Apartment", bedrooms=3)])
    assert opp.inventory_scope == "WHOLE_UNIT"


def test_room_claims_from_a_source_not_registered_for_rooms_are_not_believed(db_session):
    _src(db_session, includes_room_unit_records=False)
    [opp] = partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[
        _item(room_type="Apartment", inventory_scope="ROOM", room_availability="VERIFIED_AVAILABLE")])
    assert opp.inventory_scope == "WHOLE_UNIT" and opp.room_availability == "UNCONFIRMED"


def test_fixture_records_are_rejected(db_session):             # SR-05
    _src(db_session)
    made = partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item("T1", is_test=True), _item("E2")])
    assert [o.source_listing_id for o in made] == ["E2"]
    stats = partner_feed_adapter.sync_snapshot(db_session, source_id="pf1", items=[_item("T9", fixture=True)])
    assert stats["created"] == 0


def test_same_listing_from_two_feeds_is_one_candidate_with_both_provenances(db_session):   # SR-11
    _src(db_session, "pf1")
    _src(db_session, "pf2", webhook_secret_env=None)
    partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item("A1")])
    again = partner_feed_adapter.ingest_feed(db_session, source_id="pf2", items=[_item("B7", exact_address="12 HIGH ST, Leeds")])
    assert again == []
    rows = db_session.query(ExternalOpportunity).all()
    assert len(rows) == 1
    assert {(p["source_id"], p["source_listing_id"]) for p in rows[0].provenance} == {("pf1", "A1"), ("pf2", "B7")}
    # a different room in the same house is NOT merged
    other = partner_feed_adapter.ingest_feed(db_session, source_id="pf2", items=[_item("B8", price_minor=52000)])
    assert len(other) == 1


def test_nothing_is_merged_when_the_source_does_not_permit_the_address(db_session):
    _src(db_session, "pf1", permitted_fields=["approx_location", "room_type"])
    _src(db_session, "pf2", permitted_fields=["approx_location", "room_type"], webhook_secret_env=None)
    partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item("A1")])
    partner_feed_adapter.ingest_feed(db_session, source_id="pf2", items=[_item("B1")])
    assert db_session.query(ExternalOpportunity).count() == 2


def test_rentcast_without_a_contact_does_not_invent_one(monkeypatch):    # SR-09
    class Resp:
        def raise_for_status(self): ...
        def json(self): return [{"id": "rc1", "city": "Austin", "state": "TX", "propertyType": "Apartment",
                                 "bedrooms": 2, "price": 1500, "listingAgent": {"name": "Jo"}, "listingOffice": {}}]

    class Client:
        def get(self, *a, **k): return Resp()

    monkeypatch.setattr("app.services.external_providers.settings.rentcast_api_key", "k")
    [cand] = RentCastProvider().search(Client(), city="Austin", limit=5)
    assert cand.provider_contact is None and cand.provider_name == "Jo"


# --- signed events -----------------------------------------------------------------


def _event(**kw):
    base = {"event_id": "ev-1", "type": "source.listing.changed", "source_listing_id": "E1",
            "occurred_at": datetime.now(timezone.utc).isoformat(), "data": {}}
    base.update(kw)
    return json.dumps(base).encode()


def _sig(body, secret=SECRET, ts=None):
    ts = ts or int(time.time())
    return f"t={ts},v1={esign_webhook.sign(secret, ts, body)}"


def _post(client, body, sig=None, source="pf1"):
    return client.post(f"/api/public/external-sources/{source}/events", content=body,
                       headers={"x-zoiko-signature": sig or _sig(body), "content-type": "application/json"})


def test_bad_or_missing_signature_is_rejected(client, db_session):
    _src(db_session)
    body = _event()
    assert _post(client, body, _sig(body, secret="wrong")).json()["detail"] == "SIGNATURE_INVALID"
    assert _post(client, body, "garbage").json()["detail"] == "SIGNATURE_MALFORMED"
    assert _post(client, body, _sig(body, ts=int(time.time()) - 3600)).json()["detail"] == "TIMESTAMP_OUT_OF_TOLERANCE"
    assert _post(client, body, source="unknown").json()["detail"] == "WEBHOOK_NOT_CONFIGURED"


def test_unconfigured_secret_rejects_everything(client, db_session, monkeypatch):
    _src(db_session, webhook_secret_env=None)
    assert _post(client, _event()).json()["detail"] == "WEBHOOK_NOT_CONFIGURED"
    _src(db_session, "pf2", webhook_secret_env="NOT_SET_ANYWHERE")
    assert _post(client, _event(), source="pf2").json()["detail"] == "WEBHOOK_NOT_CONFIGURED"


def test_change_updates_permitted_fields_and_restarts_freshness(client, db_session):
    _src(db_session)
    [opp] = partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item()])
    opp.source_last_seen_at = datetime.now(timezone.utc) - timedelta(hours=5)
    db_session.flush()
    body = _event(data={"price_minor": 48000, "room_availability": "VERIFIED_AVAILABLE", "not_a_field": "x"})
    res = _post(client, body)
    assert res.status_code == 200 and res.json()["result"] == "applied"
    db_session.refresh(opp)
    assert opp.advertised_price_minor == 48000 and opp.room_availability == "VERIFIED_AVAILABLE"
    assert (datetime.now(timezone.utc) - opp.source_last_seen_at.replace(tzinfo=timezone.utc)).total_seconds() < 120


def test_replay_is_idempotent(client, db_session):                    # SR-23
    _src(db_session)
    partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item()])
    body = _event(data={"price_minor": 50000})
    assert _post(client, body).json()["result"] == "applied"
    assert _post(client, body).json()["result"] == "duplicate"
    assert db_session.query(SourceEventReceipt).count() == 1


def test_an_older_event_cannot_undo_newer_data(client, db_session):
    _src(db_session)
    [opp] = partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item()])
    old = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    res = _post(client, _event(event_id="late", occurred_at=old, data={"price_minor": 1}))
    assert res.json()["result"] == "stale_ignored"
    db_session.refresh(opp)
    assert opp.advertised_price_minor == 45000


def test_an_event_never_creates_a_listing(client, db_session):
    _src(db_session)
    assert _post(client, _event(source_listing_id="nope")).json()["result"] == "unknown_listing"
    assert db_session.query(ExternalOpportunity).count() == 0


def test_malformed_payload_and_unknown_type_rejected(client, db_session):
    _src(db_session)
    assert _post(client, b"not json").json()["detail"] == "PAYLOAD_INVALID"
    assert _post(client, _event(type="source.listing.exploded")).json()["detail"] == "PAYLOAD_INVALID"


def _released_case(db, opp):
    user = _make_user(db, email="r-ev@example.test")
    case = ExternalConversionCase(opportunity_id=opp.id, market_code="GB", state="INTRODUCTION_RELEASED")
    db.add(case)
    db.flush()
    from app.models.external_release import ProviderAgreement, RenterDisclosurePermission
    agr = ProviderAgreement(case_id=case.id, provider_ref="p", market_code="GB", terms_version="1", status="EXECUTED",
                            signature_verified=True)
    perm = RenterDisclosurePermission(case_id=case.id, renter_user_id=user.id, provider_ref="p", purpose="intro",
                                      field_set=["name"])
    db.add_all([agr, perm])
    db.flush()
    pending = IntroductionRelease(case_id=case.id, permission_id=perm.id, agreement_id=agr.id, recipient="p",
                                  allowed_fields=["name"], policy_snapshot={}, token_hash="a" * 64,
                                  expires_at=datetime.now(timezone.utc) + timedelta(hours=20))
    db.add(pending)
    db.flush()
    return case, pending


def test_removal_takes_the_candidate_down_and_revokes_pending_introductions(client, db_session):   # SR-10
    _src(db_session)
    [opp] = partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item()])
    case, pending = _released_case(db_session, opp)
    res = _post(client, _event(type="source.listing.removed"))
    assert res.json()["result"] == "applied"
    db_session.refresh(opp), db_session.refresh(pending), db_session.refresh(case)
    assert (opp.listing_status, opp.room_availability, opp.status) == ("INACTIVE", "UNAVAILABLE", "BLOCKED")
    assert pending.expires_at.replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc)
    # a completed release is never rewritten, but nothing new can be released
    assert case.state == "INTRODUCTION_RELEASED"


def test_removal_ends_an_unreleased_case_as_unavailable(client, db_session):
    _src(db_session)
    [opp] = partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item()])
    case = ExternalConversionCase(opportunity_id=opp.id, market_code="GB", state="RENTER_PERMISSION_GRANTED")
    db_session.add(case)
    db_session.flush()
    _post(client, _event(event_id="rm", type="source.listing.removed"))
    db_session.refresh(case)
    assert case.state == "UNAVAILABLE"


def test_removal_is_honoured_even_from_a_suspended_source_but_changes_are_not(client, db_session):
    row = _src(db_session)
    partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item()])
    row.status = "SUSPENDED"
    db_session.flush()
    assert _post(client, _event(event_id="c1", data={"price_minor": 9})).json()["detail"] == "SOURCE_NOT_ACTIVE"
    assert _post(client, _event(event_id="r1", type="source.listing.removed")).json()["result"] == "applied"


# --- reconcile and retention -------------------------------------------------------


def test_reconcile_dry_run_reports_and_writes_nothing(db_session):
    _src(db_session)
    partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[_item("E1"), _item("E2", price_minor=50000)])
    report = reconcile(db_session, source_id="pf1", items=[_item("E1"), _item("E3", price_minor=60000)], dry_run=True)
    assert (report["to_add"], report["to_refresh"], report["to_remove"], report["to_take_down"]) == (1, 1, 1, 0)
    assert db_session.query(ExternalOpportunity).count() == 2


def test_reconcile_apply_takes_down_listings_already_asked_about(db_session):
    _src(db_session)
    first, second = partner_feed_adapter.ingest_feed(db_session, source_id="pf1",
                                                     items=[_item("E1"), _item("E2", price_minor=50000)])
    user = _make_user(db_session, email="r-rc@example.test")
    db_session.add(ProviderOutreach(opportunity_id=second.id, requested_by_user_id=user.id, channel="EMAIL"))
    db_session.flush()
    report = reconcile(db_session, source_id="pf1", items=[], dry_run=False)
    assert report["to_take_down"] == 1 and report["to_remove"] == 1
    remaining = db_session.query(ExternalOpportunity).all()
    assert [o.source_listing_id for o in remaining] == ["E2"] and remaining[0].listing_status == "INACTIVE"


def test_reconcile_refuses_a_lapsed_licence_a_kill_switch_and_other_modes(db_session):
    _src(db_session, licence_expires_at=datetime.now(timezone.utc) - timedelta(days=1))
    with pytest.raises(ReconcileRefused) as exc:
        reconcile(db_session, source_id="pf1", items=[], dry_run=True)
    assert "LICENCE_EXPIRED" in exc.value.reasons
    _src(db_session, "api1", acquisition_mode="LICENSED_API", webhook_secret_env=None)
    with pytest.raises(ReconcileRefused, match="NOT_A_PARTNER_FEED"):
        reconcile(db_session, source_id="api1", items=[], dry_run=True)
    with pytest.raises(ReconcileRefused, match="SOURCE_UNKNOWN"):
        reconcile(db_session, source_id="ghost", items=[], dry_run=True)


def test_retention_purges_only_unacted_records_past_the_window(db_session):      # SR-22
    _src(db_session, retention_days=30)
    old, kept, young = partner_feed_adapter.ingest_feed(
        db_session, source_id="pf1",
        items=[_item("O1"), _item("K1", price_minor=1), _item("Y1", price_minor=2)])
    long_ago = datetime.now(timezone.utc) - timedelta(days=40)
    old.discovered_at = kept.discovered_at = long_ago
    db_session.add(ExternalConversionCase(opportunity_id=kept.id, market_code="GB", state="DISCOVERED"))
    db_session.flush()
    assert purge_expired(db_session) == 1
    assert {o.source_listing_id for o in db_session.query(ExternalOpportunity)} == {"K1", "Y1"}
    assert purge_expired(db_session) == 0


# --- release gate -----------------------------------------------------------------


def test_release_is_blocked_when_the_room_is_gone_or_stale():
    from app.services.external_conversion import ReleaseFacts, release_blockers

    ready = dict(market_approved=True, source_rights_valid=True, agreement_executed_effective=True,
                 agreement_signature_verified=True, provider_verified_for_property=True,
                 renter_permission_granted=True, state="INTRODUCTION_AUTHORIZED")
    assert release_blockers(ReleaseFacts(**ready)) == []
    assert release_blockers(ReleaseFacts(**ready, room_still_available=False)) == ["ROOM_UNAVAILABLE_OR_STALE"]
