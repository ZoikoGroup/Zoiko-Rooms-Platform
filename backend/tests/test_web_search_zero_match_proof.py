"""ZR-SEARCH-003 D01 for the website room search only (T02, T03, T45).

* A failed internal search is INDETERMINATE: never "no rooms", and external
  sources are never checked (T03).
* External discovery needs a valid signed zero-match proof (T02).
* Internal matches never open the external branch (T45 / T01).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models.feature_flag import FeatureFlag
from app.services import search_proof
from app.services.search_orchestrator import orchestrator
from app.services.source_rights_registry import registry
from tests.test_public_room_search import DEMO_RULE, URL
from tests.test_search_orchestrator import _seed_listing

pytestmark = pytest.mark.usefixtures("external_activated")


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    from app.core.config import settings

    registry._cache = None
    monkeypatch.setattr(settings, "public_room_search_rate_limit_max", 1000)
    yield
    registry._cache = None


def _public_flag(db):
    db.add(FeatureFlag(name="external.public_search_fallback", value=True, note="t", enabled_by="t"))
    db.flush()


def _query(**kw):
    base = dict(q=None, city="Leeds", country="UK", min_price=None, max_price=None, room_type=None)
    return SimpleNamespace(**{**base, **kw})


# --- proof module -----------------------------------------------------------


def test_proof_round_trip_and_filter_binding():
    c = search_proof.web_criteria(_query())
    p = search_proof.sign_zero_match("q_1", c, 0)
    assert search_proof.verify_zero_match(p, c)
    assert not search_proof.verify_zero_match(p, search_proof.web_criteria(_query(city="York")))


def test_proof_cannot_be_issued_for_nonzero_or_missing():
    with pytest.raises(ValueError):
        search_proof.sign_zero_match("q_1", {}, 3)
    assert not search_proof.verify_zero_match(None, {})


def test_proof_expires_and_rejects_tampering():
    c = search_proof.web_criteria(_query())
    p = search_proof.sign_zero_match("q_1", c, 0)
    later = datetime.now(timezone.utc) + search_proof.PROOF_TTL + timedelta(seconds=1)
    assert not search_proof.verify_zero_match(p, c, now=later)
    forged = search_proof.ZeroMatchProof(p.search_id, p.filter_hash, "idx-forged", 0, p.checked_at, p.signature)
    assert not search_proof.verify_zero_match(forged, c)


# --- website route ----------------------------------------------------------


def test_internal_failure_is_indeterminate_and_skips_external(client, db_session, monkeypatch):
    _public_flag(db_session)
    registry._cache = dict(DEMO_RULE)

    def boom(*a, **k):
        raise RuntimeError("index offline")

    monkeypatch.setattr(orchestrator, "_search_internal", boom)
    # External must never run, even though the flag and a source are enabled.
    monkeypatch.setattr(orchestrator, "search", lambda *a, **k: pytest.fail("external branch ran"))

    res = client.post(URL, json={"city": "Leeds", "country": "UK"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["state"] == "INDETERMINATE"
    assert body["external_search_status"] == "INTERNAL_SEARCH_FAILED"
    assert body["external_matches"] == [] and body["internal_results"] == []
    assert "have not checked external sources" in body["disclosure_text"]


def test_zero_internal_with_proof_reaches_external(client, db_session):
    _public_flag(db_session)
    registry._cache = dict(DEMO_RULE)
    body = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()
    assert body["state"] == "EXTERNAL_DISCOVERED"


def test_invalid_proof_blocks_external(client, db_session, monkeypatch):
    _public_flag(db_session)
    registry._cache = dict(DEMO_RULE)
    monkeypatch.setattr("app.api.routes.public_room_search.verify_zero_match", lambda *a, **k: False)
    body = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()
    assert body["state"] == "INTERNAL_ZERO"
    assert body["external_matches"] == []


def test_internal_match_never_opens_external(client, db_session):
    _public_flag(db_session)
    registry._cache = dict(DEMO_RULE)
    _seed_listing(db_session, slug="listed-1", city="London")
    body = client.post(URL, json={"city": "London", "country": "UK"}).json()
    assert body["state"] == "INTERNAL_VERIFIED"
    assert body["external_matches"] == []


# --- Appendix D message codes ------------------------------------------------


def test_message_codes_for_website_states(client, db_session, monkeypatch):
    registry._cache = dict(DEMO_RULE)
    body = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()  # public flag off
    assert body["state"] == "INTERNAL_ZERO" and body["message_code"] == "ZR-SRCH-002"

    _public_flag(db_session)
    body = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()
    assert body["state"] == "EXTERNAL_DISCOVERED" and body["message_code"] == "ZR-EXT-003"

    monkeypatch.setattr(orchestrator, "_search_internal", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    body = client.post(URL, json={"city": "Leeds", "country": "UK"}).json()
    assert body["message_code"] == "ZR-SRCH-001"


# --- T05: authority that lapsed after publication ----------------------------


def _listing_with_room(db, slug, *, authority):
    """A published listing on a room; ``authority`` is 'valid' | 'revoked' | 'never'."""
    from app.models.party import Party
    from app.models.property import Property
    from app.models.room import Room
    from tests.conftest import make_room_publishable

    party = Party(party_type="renter", status="active", jurisdiction="GB")
    db.add(party)
    db.flush()
    prop = Property(owner_party_id=party.id, address=f"{slug} St", city="York", status="active")
    db.add(prop)
    db.flush()
    room = Room(property_id=prop.id, room_type="private_room", size=100, has_ensuite=True, status="active")
    db.add(room)
    db.flush()
    listing = _seed_listing(db, slug=slug, city="York")
    listing.room_id = room.id
    db.flush()
    if authority != "never":
        make_room_publishable(db, room)
        if authority == "revoked":
            from app.models.authority_verification import AuthorityVerification
            for v in db.query(AuthorityVerification).filter_by(property_id=prop.id):
                v.state = "REVOKED"
            db.flush()
    return listing


def test_lapsed_authority_listing_is_excluded_and_audited(client, db_session):
    _listing_with_room(db_session, "good-room", authority="valid")
    _listing_with_room(db_session, "lapsed-room", authority="revoked")
    body = client.post(URL, json={"city": "York", "country": "UK"}).json()
    slugs = [r["slug"] for r in body["internal_results"]]
    assert slugs == ["good-room"] and body["internal_matches"] == 1
    from app.models.audit import AuditEvent
    assert db_session.query(AuditEvent).filter(AuditEvent.action == "external.listing_authority_defect").count() == 1


def test_only_lapsed_listing_reads_as_no_match_not_external(client, db_session):
    _public_flag(db_session)
    registry._cache = dict(DEMO_RULE)
    _listing_with_room(db_session, "lapsed-room", authority="revoked")
    body = client.post(URL, json={"city": "York", "country": "UK"}).json()
    assert body["internal_results"] == [] and body["state"] == "INTERNAL_ZERO"
    assert body["message_code"] == "ZR-SRCH-002"


def test_listing_without_any_authority_record_still_shows(client, db_session):
    _listing_with_room(db_session, "legacy-room", authority="never")
    body = client.post(URL, json={"city": "York", "country": "UK"}).json()
    assert [r["slug"] for r in body["internal_results"]] == ["legacy-room"]
