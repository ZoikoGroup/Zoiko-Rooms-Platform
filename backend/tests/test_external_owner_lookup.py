"""Owner lookup (RentCast /v1/properties): off by default, gated by the registry, one request per address,
stored encrypted, "no owner" remembered, wrong-house records discarded. No real request is ever made."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.external_search import ExternalOwnerRecord
from app.services import external_owner_lookup as owners
from app.services import source_budget
from app.services.source_rights_registry import registry

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
ADDRESS = "5500 Grand Lake Dr, San Antonio, TX 78244"
RECORD = {
    "formattedAddress": ADDRESS, "zipCode": "78244",
    "owner": {
        "names": ["Pat Q Example", "Sam Example"], "type": "Individual",
        "mailingAddress": {"formattedAddress": "9 Mail St, Austin, TX 78701"},
    },
    "ownerOccupied": True,
}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(settings, "rentcast_owner_lookup_enabled", True)
    monkeypatch.setattr(settings, "rentcast_api_key", "test-key")
    monkeypatch.setattr(settings, "external_owner_cache_days", 30)
    registry._cache = {"rentcast": {
        "source_id": "rentcast", "tier": "ACTIVE", "is_active": True, "contact_extraction_permitted": True,
    }}
    yield
    registry._cache = None


def _client(handler, calls: list):
    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    return httpx.Client(transport=httpx.MockTransport(wrapped))


def _ok(body):
    return lambda request: httpx.Response(200, json=body)


def test_finds_and_stores_owner_encrypted(db_session):
    calls: list = []
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=_client(_ok([RECORD]), calls), now=NOW)
    assert res.status == owners.FOUND and res.request_made and len(calls) == 1
    assert res.owner.names == ("Pat Q Example", "Sam Example") and res.owner.owner_type == "Individual"
    assert res.owner.mailing_address == "9 Mail St, Austin, TX 78701" and res.owner.owner_occupied is True
    assert calls[0].url.params["address"] == ADDRESS and calls[0].headers["x-api-key"] == "test-key"
    stored = " ".join(str(r.payload_encrypted) for r in db_session.scalars(select(ExternalOwnerRecord)))
    assert stored and "Pat" not in stored and "Mail St" not in stored
    again = owners.load_owner(db_session, "L1", now=NOW + timedelta(days=1))
    assert again.names == ("Pat Q Example", "Sam Example")


def test_second_lookup_for_same_address_makes_no_request(db_session):
    calls: list = []
    c = _client(_ok(RECORD), calls)
    owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW)
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW + timedelta(days=2))
    assert res.status == owners.CACHED_FOUND and not res.request_made and len(calls) == 1


def test_expired_answer_is_asked_again(db_session):
    calls: list = []
    c = _client(_ok(RECORD), calls)
    owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW)
    owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW + timedelta(days=31))
    assert len(calls) == 2
    assert owners.load_owner(db_session, "L1", now=NOW + timedelta(days=100)) is None


def test_no_owner_on_record_is_remembered_so_it_is_not_billed_again(db_session):
    calls: list = []
    thin = {"formattedAddress": ADDRESS, "zipCode": "78244", "bedrooms": 1}  # the Dallas-style sparse record
    c = _client(_ok([thin]), calls)
    first = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW)
    second = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW + timedelta(days=1))
    assert first.status == owners.NOT_FOUND and first.owner is None
    assert second.status == owners.CACHED_NOT_FOUND and len(calls) == 1
    assert owners.load_owner(db_session, "L1", now=NOW) is None


def test_404_means_no_record_and_is_remembered(db_session):
    calls: list = []
    c = _client(lambda r: httpx.Response(404, json={"message": "not found"}), calls)
    assert owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW).status == owners.NOT_FOUND
    assert owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW).status == owners.CACHED_NOT_FOUND
    assert len(calls) == 1


def test_a_record_for_another_house_is_never_attached(db_session):
    other = {**RECORD, "formattedAddress": "9999 Other St, San Antonio, TX 78244"}
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=_client(_ok([other]), []), now=NOW)
    assert res.status == owners.NOT_FOUND and res.owner is None


def test_a_record_in_another_zip_is_never_attached(db_session):
    other = {**RECORD, "formattedAddress": "5500 Grand Lake Dr, Dallas, TX 75001", "zipCode": "75001"}
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=_client(_ok([other]), []), now=NOW)
    assert res.status == owners.NOT_FOUND


def test_unit_text_may_differ_between_listing_and_record(db_session):
    rec = {**RECORD, "formattedAddress": "10830 Stone Canyon Rd, Apt 2209, Dallas, TX 75230", "zipCode": "75230"}
    res = owners.lookup_owner(
        db_session, external_id="L2", address="10830 Stone Canyon Rd, # 2209, Dallas, TX 75230",
        client=_client(_ok([rec]), []), now=NOW,
    )
    assert res.status == owners.FOUND


def test_off_by_default_sends_nothing(db_session, monkeypatch):
    monkeypatch.setattr(settings, "rentcast_owner_lookup_enabled", False)
    calls: list = []
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=_client(_ok([RECORD]), calls), now=NOW)
    assert res.status == owners.DISABLED and calls == []


def test_the_setting_is_off_in_code(monkeypatch):
    from app.core.config import Settings

    monkeypatch.delenv("RENTCAST_OWNER_LOOKUP_ENABLED", raising=False)
    assert Settings.model_fields["rentcast_owner_lookup_enabled"].default is False


def test_no_key_and_no_address(db_session, monkeypatch):
    calls: list = []
    c = _client(_ok([RECORD]), calls)
    assert owners.lookup_owner(db_session, external_id="L1", address=None, client=c, now=NOW).status == owners.NO_ADDRESS
    monkeypatch.setattr(settings, "rentcast_api_key", "")
    assert owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW).status == owners.NOT_CONFIGURED
    assert calls == []


@pytest.mark.parametrize("change,reason", [
    ({"contact_extraction_permitted": False}, "CONTACT_EXTRACTION_NOT_PERMITTED"),
    ({"kill_switch": True}, "KILL_SWITCH"),
    ({"allow_cache": False}, "CACHE_NOT_ALLOWED"),
])
def test_registry_can_forbid_the_lookup(db_session, change, reason):
    registry._cache = {"rentcast": {**registry._cache["rentcast"], **change}}
    calls: list = []
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=_client(_ok([RECORD]), calls), now=NOW)
    assert res.status == owners.NOT_ALLOWED and reason in res.reasons and calls == []


def test_source_not_in_registry_is_refused(db_session):
    registry._cache = {}
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=_client(_ok([RECORD]), []), now=NOW)
    assert res.status == owners.NOT_ALLOWED


def test_monthly_cap_stops_the_request(db_session, monkeypatch):
    monkeypatch.setattr(source_budget, "try_consume", lambda *a, **k: False)
    calls: list = []
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=_client(_ok([RECORD]), calls), now=NOW)
    assert res.status == owners.BUDGET_EXHAUSTED and calls == []


def test_server_error_never_raises_and_stores_nothing(db_session):
    calls: list = []
    c = _client(lambda r: httpx.Response(500, json={}), calls)
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW)
    assert res.status == owners.ERROR and db_session.scalars(select(ExternalOwnerRecord)).first() is None


def test_changed_address_for_same_listing_is_asked_again(db_session):
    calls: list = []
    c = _client(_ok([RECORD]), calls)
    owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=c, now=NOW)
    owners.lookup_owner(db_session, external_id="L1", address="5500 Grand Lake Dr Unit 2, San Antonio, TX 78244", client=c, now=NOW)
    assert len(calls) == 2


def test_organisation_owner_and_junk_fields(db_session):
    rec = {**RECORD, "owner": {"names": ["Acme Holdings LLC", None, {"x": 1}], "type": "Weird"}, "ownerOccupied": "yes"}
    res = owners.lookup_owner(db_session, external_id="L1", address=ADDRESS, client=_client(_ok([rec]), []), now=NOW)
    assert res.owner.names == ("Acme Holdings LLC",) and res.owner.owner_type is None
    assert res.owner.mailing_address is None and res.owner.owner_occupied is None


def test_cached_listing_address_reads_the_encrypted_listing_cache(db_session):
    from app.services import external_listing_store as store
    from app.services.external_providers import ExternalCandidate

    store.save(db_session, "rentcast", "San Antonio", [ExternalCandidate(source_id="rentcast", external_id="L9", exact_address=ADDRESS)], now=NOW)
    assert owners.cached_listing_address(db_session, "L9") == ADDRESS
    assert owners.cached_listing_address(db_session, "nope") is None
