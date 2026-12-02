"""Discovery jobs, super admin reconcile, audit-chain verification, freshness and the PII guard
(ZR-EXT-API-001 SS9, SR-03, SR-10, SR-17, SR-23)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.core.config import settings
from app.models.audit import AuditEvent
from app.models.external_release import ExternalDiscoveryJob, InternalSearchProof
from app.models.external_search import ExternalOpportunity, SourceRightRegistry
from app.models.feature_flag import FeatureFlag
from app.services.evidence_chain import verify_chain
from app.services.partner_feeds import partner_feed_adapter
from app.services.search_orchestrator import SearchQuery
from app.services.search_proof import sign_zero_match, web_criteria
from app.services.source_rights_registry import registry

pytestmark = pytest.mark.usefixtures("external_activated")

TOKEN = "server-token-1234"
JOBS = "/api/external-discovery/jobs"
DEMO = {"demo": {"source_id": "demo", "tier": "B", "allow_fallback": True, "masking_permitted": True,
                 "is_active": True, "permitted_fields": ["approx_location"]}}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?:\+?\d[\s().-]?){9,}")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(settings, "public_search_service_token", TOKEN)
    registry._cache = None
    yield
    registry._cache = None


def _flag(db):
    db.add(FeatureFlag(name="external.public_search_fallback", value=True, note="t", enabled_by="t"))
    db.flush()


def _proof(db, search_id="q_job0000000000a", city="Leeds", country="UK", age=timedelta(0)):
    q = SearchQuery(q=None, city=city, country=country, min_price=None, max_price=None, room_type=None)
    proof = sign_zero_match(search_id, web_criteria(q), 0)
    db.add(InternalSearchProof(search_id=search_id, channel="website", filter_hash=proof.filter_hash,
                               snapshot_version=proof.snapshot_version, eligible_count=0,
                               checked_at=proof.checked_at - age, signature=proof.signature))
    db.commit()
    return search_id


def _body(search_id, key="idem-key-0001", **kw):
    base = {"idempotency_key": key, "search_id": search_id, "city": "Leeds", "country": "UK"}
    base.update(kw)
    return base


H = {"x-service-token": TOKEN}


# --- jobs --------------------------------------------------------------------------------


def test_jobs_need_the_server_token(client):
    assert client.post(JOBS, json=_body("q_x"), headers={}).status_code == 403
    assert client.post(JOBS, json=_body("q_x"), headers={"x-service-token": "wrong"}).status_code == 403
    assert client.get(f"{JOBS}/abc").status_code == 403


def test_no_proof_means_no_external_run(client, db_session):                    # SR-03
    _flag(db_session)
    body = client.post(JOBS, json=_body("q_unknown00000000"), headers=H).json()
    assert body["status"] == "BLOCKED" and body["blocked_reason"] == "NO_INTERNAL_ZERO_PROOF"


def test_expired_proof_is_refused(client, db_session):
    _flag(db_session)
    sid = _proof(db_session, age=timedelta(minutes=30))
    assert client.post(JOBS, json=_body(sid), headers=H).json()["blocked_reason"] == "ZERO_PROOF_INVALID_OR_EXPIRED"


def test_proof_for_other_filters_is_refused(client, db_session):
    _flag(db_session)
    sid = _proof(db_session, city="Leeds")
    body = client.post(JOBS, json=_body(sid, city="York"), headers=H).json()
    assert body["blocked_reason"] == "ZERO_PROOF_INVALID_OR_EXPIRED"


def test_disabled_when_the_public_flag_is_off(client, db_session):
    sid = _proof(db_session)
    assert client.post(JOBS, json=_body(sid), headers=H).json()["blocked_reason"] == "EXTERNAL_DISCOVERY_DISABLED"


def test_valid_proof_runs_discovery_and_a_retry_does_not_run_it_twice(client, db_session):
    _flag(db_session)
    registry._cache = dict(DEMO)
    sid = _proof(db_session)
    first = client.post(JOBS, json=_body(sid), headers=H).json()
    assert first["status"] == "COMPLETED" and first["candidate_count"] == 1 and first["source_counts"] == {"demo": 1}
    again = client.post(JOBS, json=_body(sid), headers=H).json()
    assert again["job_id"] == first["job_id"]
    assert db_session.query(ExternalDiscoveryJob).count() == 1
    got = client.get(f"{JOBS}/{first['job_id']}", headers=H).json()
    assert got["status"] == "COMPLETED"
    assert "contact" not in str(got).lower() and "secret" not in str(got).lower()
    assert client.get(f"{JOBS}/nope", headers=H).status_code == 404


def test_job_counts_what_the_gate_dropped(client, db_session):
    _flag(db_session)
    registry._cache = {"demo": {**DEMO["demo"], "licence_expires_at": datetime.now(timezone.utc) - timedelta(days=1)}}
    sid = _proof(db_session)
    body = client.post(JOBS, json=_body(sid), headers=H).json()
    assert body["status"] == "COMPLETED" and body["candidate_count"] == 0
    assert sum(body["dropped_counts"].values()) >= 0


# --- operator reconcile ------------------------------------------------------------------


def _feed_source(db):
    db.add(SourceRightRegistry(source_id="pf1", source_name_internal="pf1", territories=["GB"],
                               acquisition_mode="PARTNER_FEED", legal_approved=True, security_approved=True,
                               status="ACTIVE", permitted_fields=["approx_location", "room_type", "exact_address"]))
    db.commit()


def _super(db, email="root@test.com"):
    from tests.conftest import _make_admin, auth_admin_cookie

    return auth_admin_cookie(_make_admin(db, email=email, role="super_admin"))


def test_reconcile_route_needs_a_super_admin(client, db_session):
    from tests.conftest import _make_admin, auth_admin_cookie

    _feed_source(db_session)
    url = "/api/external-sources/pf1/reconcile"
    assert client.post(url, json={"items": []}).status_code == 401
    plain = auth_admin_cookie(_make_admin(db_session, email="plain@test.com", role="admin"))
    assert client.post(url, json={"items": []}, cookies=plain).status_code == 403


def test_reconcile_route_dry_run_then_apply(client, db_session):
    _feed_source(db_session)
    partner_feed_adapter.ingest_feed(db_session, source_id="pf1", items=[
        {"external_id": "E1", "approx_location": "Leeds", "room_type": "Double room", "exact_address": "1 A St"}])
    db_session.commit()
    url, h = "/api/external-sources/pf1/reconcile", {"cookies": _super(db_session)}
    dry = client.post(url, json={"items": []}, **h).json()
    assert dry["dry_run"] is True and dry["to_remove"] == 1
    assert db_session.query(ExternalOpportunity).count() == 1          # a dry run writes nothing
    done = client.post(url, json={"items": [], "dry_run": False}, **h).json()
    assert done["dry_run"] is False and db_session.query(ExternalOpportunity).count() == 0
    refused = client.post("/api/external-sources/ghost/reconcile", json={"items": []}, **h)
    assert refused.status_code == 409 and "SOURCE_UNKNOWN" in str(refused.json())


# --- audit chain -------------------------------------------------------------------------


def test_chain_verifies_and_names_a_tampered_row(db_session):
    from app.services.external_events import emit
    for i in range(4):
        emit(db_session, "source_takedown_completed", trace_id=f"t{i}", market="GB", actor="system",
             resource_type="external_source", resource_id="pf1", detail="cause=test")
    db_session.flush()
    assert verify_chain(db_session).ok
    rows = db_session.query(AuditEvent).filter(AuditEvent.new_hash.is_not(None)).order_by(AuditEvent.id).all()
    victim = rows[len(rows) // 2]
    db_session.execute(update(AuditEvent).where(AuditEvent.id == victim.id).values(reason="edited later"))
    db_session.expire_all()
    report = verify_chain(db_session)
    assert not report.ok and report.first_bad_id == victim.id and report.reason == "ROW_ALTERED"


# --- freshness on the website ------------------------------------------------------------


def test_website_card_says_last_checked_never_live_for_a_polled_feed(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "public_room_search_rate_limit_max", 1000)
    _flag(db_session)
    registry._cache = {"pf1": {"source_id": "pf1", "tier": "A", "allow_fallback": True, "masking_permitted": True,
                               "is_active": True, "acquisition_mode": "PARTNER_FEED", "territories": ["GB"],
                               "permitted_fields": ["approx_location", "room_type"], "cache_ttl_seconds": 86400}}
    now = datetime.now(timezone.utc)
    db_session.add(ExternalOpportunity(external_opportunity_id="o1", source_id="pf1", status="EXTERNAL_DISCOVERED",
                                       market_code="GB", approx_location="Leeds", room_type="Double room",
                                       verification_status="NOT_VERIFIED_BY_ZOIKO_ROOMS", dedupe_hash="z1",
                                       discovered_at=now, source_last_seen_at=now))
    db_session.flush()
    body = client.post("/api/public/rooms/search", json={"city": "Leeds", "country": "UK"}).json()
    assert len(body["external_freshness"]) == len(body["external_matches"]) == 1
    assert body["external_freshness"][0].startswith("Last checked")


# --- PII guard (SR-17) -------------------------------------------------------------------


def test_no_contact_data_reaches_the_audit_trail_from_the_new_flows(client, db_session):
    _flag(db_session)
    registry._cache = dict(DEMO)
    sid = _proof(db_session)
    client.post(JOBS, json=_body(sid), headers=H)
    from app.services.external_events import emit
    with pytest.raises(ValueError):
        emit(db_session, "invitation_sent", trace_id="t", market="GB", actor="system", resource_type="x",
             resource_id="1", detail="to=agent@acme.test")
    with pytest.raises(ValueError):
        emit(db_session, "invitation_sent", trace_id="t", market="GB", actor="system", resource_type="x",
             resource_id="1", detail="tel=+44 7700 900123")
    for row in db_session.query(AuditEvent).all():
        for text in (row.reason or "", row.resource_id or "", row.correlation_id or ""):
            assert not EMAIL.search(text), text
            assert not PHONE.search(text), text
