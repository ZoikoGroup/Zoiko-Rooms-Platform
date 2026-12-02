"""RentCast API fit: the state hint, the recency window, the one-listing recheck (GET /listings/rental/long-term/{id})
and units in one building staying separate."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings
from app.models.external_search import ExternalListingCache, ExternalOpportunity
from app.services import external_providers as ep
from app.services import external_source_recheck as rc
from app.services import source_budget
from app.services import source_health
from app.services.external_inventory import canonical_key
from app.services.external_search_region import region_hint, split_city_region, state_code
from app.services.source_rights_registry import registry

from tests.test_external_interests_admin import BASE, _ck, _pending, _setup, _signed_up  # noqa: F401

# The imported _setup fixture replaces httpx.Client for every test in this module; keep the real one for our own mocks.
REAL_CLIENT = httpx.Client


# -- the state a visitor means ---------------------------------------------------------------------------------

@pytest.mark.parametrize("text, region, expected", [
    ("Palmer, MA", None, ("Palmer", "MA")),
    ("Palmer, Massachusetts", None, ("Palmer", "MA")),
    ("Palmer,AK", None, ("Palmer", "AK")),
    ("New Haven, connecticut.", None, ("New Haven", "CT")),
    ("Palmer", "ma", ("Palmer", "MA")),
    ("Palmer, MA", "AK", ("Palmer", "AK")),  # an explicit region wins
    ("Palmer", None, ("Palmer", None)),
    ("Springfield, Narnia", None, ("Springfield, Narnia", None)),  # not a state: left alone
    ("Leeds, UK", None, ("Leeds, UK", None)),
])
def test_city_and_state_are_split_only_when_the_state_is_real(text, region, expected):
    assert split_city_region(text, region) == expected


def test_state_codes_from_names_and_codes():
    assert state_code("Massachusetts") == "MA" and state_code("mi") == "MI" and state_code("District of Columbia") == "DC"
    assert state_code("Narnia") is None and state_code("") is None


# -- what is sent to the source ----------------------------------------------------------------------------------

def _rows(n=2):
    return [{"id": f"L{i}", "city": "Palmer", "state": "MA", "formattedAddress": f"{i} Main St, Palmer, MA 01069",
             "price": 1500, "propertyType": "Apartment", "daysOnMarket": 10} for i in range(n)]


def _search(monkeypatch, region=None, days=60):
    monkeypatch.setattr(settings, "rentcast_api_key", "k")
    monkeypatch.setattr(settings, "external_max_days_on_market", days)
    seen = {}

    def handler(request):
        seen.update(dict(request.url.params))
        return httpx.Response(200, json=_rows())

    with REAL_CLIENT(transport=httpx.MockTransport(handler)) as client, region_hint(region):
        ep.RentCastProvider().search(client, city="Palmer", limit=10)
    return seen


def test_the_state_and_the_recency_window_are_sent_to_the_source(monkeypatch):
    sent = _search(monkeypatch, region="MA", days=60)
    assert sent["state"] == "MA" and sent["daysOld"] == "1-60" and sent["status"] == "Active" and sent["city"] == "Palmer"


def test_no_state_hint_sends_no_state_and_a_zero_window_sends_no_recency(monkeypatch):
    sent = _search(monkeypatch, region=None, days=0)
    assert "state" not in sent and "daysOld" not in sent


def test_stored_results_are_keyed_by_state_and_window_so_old_stale_results_are_not_reused(monkeypatch):
    monkeypatch.setattr(settings, "external_max_days_on_market", 60)
    plain = ep._scope("rentcast", "Birmingham")
    with region_hint("MI"):
        michigan = ep._scope("rentcast", "Birmingham")
    with region_hint("AL"):
        alabama = ep._scope("rentcast", "Birmingham")
    assert len({plain, michigan, alabama}) == 3 and "d60" in plain
    monkeypatch.setattr(settings, "external_max_days_on_market", 90)
    assert ep._scope("rentcast", "Birmingham") != plain  # a new window is a new question
    assert ep._scope("domain_au", "Sydney") == "Sydney"   # other sources are untouched


def test_the_website_route_gives_the_source_the_state_but_the_internal_search_the_plain_city(client, db_session, monkeypatch):
    captured = {}
    import app.api.routes.public_room_search as route

    real = route.orchestrator.search

    def spy(db, query, **kw):
        from app.services.external_search_region import search_region

        captured["city"], captured["region"] = query.city, search_region.get()
        return real(db, query, **kw)

    monkeypatch.setattr(route.orchestrator, "search", spy)
    client.post("/api/public/rooms/search", json={"city": "Palmer, MA", "country": "United States"})
    assert captured == {"city": "Palmer", "region": "MA"}  # the source gets the state; the internal search the plain city


# -- one building, separate units -----------------------------------------------------------------------------------

def test_units_in_one_building_stay_separate_listings():
    a = canonical_key("856 N Old Woodward Ave, Apt 1, Birmingham, MI 48009", scope="WHOLE_UNIT", price_minor=210000, room_type="Apartment")
    b = canonical_key("856 N Old Woodward Ave, Apt 2, Birmingham, MI 48009", scope="WHOLE_UNIT", price_minor=210000, room_type="Apartment")
    c = canonical_key("856 N Old Woodward Ave, Apt 1, Birmingham, MI 48009", scope="WHOLE_UNIT", price_minor=210000, room_type="Apartment")
    assert a != b and a == c  # the same unit seen twice merges; different units do not


# -- the one-listing recheck ------------------------------------------------------------------------------------------

@pytest.fixture(autouse=False)
def _rc(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "rentcast_api_key", "k")
    monkeypatch.setattr(settings, "rentcast_monthly_request_cap", 10)
    monkeypatch.setattr(source_budget, "usage_path", lambda: tmp_path / "usage.json")
    source_health.health.reset()
    registry._cache = {"rentcast": {"source_id": "rentcast", "tier": "ACTIVE", "is_active": True, "allow_direct_contact": True,
                                    "outreach_channels": ["EMAIL"], "acquisition_mode": "LICENSED_API"}}
    yield
    registry._cache = None


def _client(status=200, body=None, calls=None):
    def handler(request):
        if calls is not None:
            calls.append(str(request.url))
        return httpx.Response(status, json=body if body is not None else {})
    return REAL_CLIENT(transport=httpx.MockTransport(handler))


def test_an_active_listing_is_reported_active_with_its_dates(_rc):
    calls = []
    body = {"id": "L1", "status": "Active", "lastSeenDate": "2026-12-01T00:00:00.000Z", "daysOnMarket": 12, "removedDate": None}
    res = rc.fetch_status("2005-Arborside-Dr,-Austin,-TX-78754", client=_client(200, body, calls))
    assert res.status == rc.ACTIVE and res.request_made and res.last_seen_at.date().isoformat() == "2026-12-01"
    assert res.days_on_market == 12 and not res.gone
    # the id is sent as the source writes it, commas included (a percent-encoded comma is not recognised: it caused a false 404)
    assert calls == ["https://api.rentcast.io/v1/listings/rental/long-term/2005-Arborside-Dr,-Austin,-TX-78754"]


def test_only_an_inactive_listing_is_gone_a_404_is_not(_rc):
    inactive = rc.fetch_status("L1", client=_client(200, {"status": "Inactive", "removedDate": "2026-11-20T00:00:00.000Z"}))
    assert inactive.status == rc.INACTIVE and inactive.gone and inactive.removed_at.date().isoformat() == "2026-11-20"
    unknown = rc.fetch_status("L1", client=_client(404))
    assert unknown.status == rc.NOT_FOUND and not unknown.gone  # an unrecognised id says nothing about the room


def test_ids_with_awkward_characters_are_encoded_but_commas_are_not():
    assert rc._item_url("3034-N-33rd-Pl,-Phoenix,-AZ-85018").endswith("/3034-N-33rd-Pl,-Phoenix,-AZ-85018")
    assert rc._item_url("a b/c#d").endswith("/a%20b%2Fc%23d")


def test_a_bad_answer_or_server_error_changes_nothing(_rc):
    assert rc.fetch_status("L1", client=_client(200, {"status": "Pending"})).status == rc.ERROR
    assert rc.fetch_status("L1", client=_client(500)).status == rc.ERROR
    assert rc.fetch_status("L1", client=_client(200, ["not", "an", "object"])).status == rc.ERROR


def test_no_request_without_a_key_rights_or_allowance(monkeypatch, _rc):
    calls = []
    monkeypatch.setattr(settings, "rentcast_api_key", "")
    assert rc.fetch_status("L1", client=_client(200, {}, calls)).status == rc.NOT_CONFIGURED
    monkeypatch.setattr(settings, "rentcast_api_key", "k")
    registry._cache = {"rentcast": {"source_id": "rentcast", "is_active": True, "kill_switch": True}}
    assert rc.fetch_status("L1", client=_client(200, {}, calls)).status == rc.NOT_ALLOWED
    registry._cache = {"rentcast": {"source_id": "rentcast", "is_active": True}}
    monkeypatch.setattr(settings, "rentcast_monthly_request_cap", 1)
    source_budget.try_consume("rentcast", 1)
    assert rc.fetch_status("L1", client=_client(200, {}, calls)).status == rc.BUDGET_EXHAUSTED
    assert calls == []  # nothing was asked in any of those


def test_the_route_takes_a_withdrawn_room_down_and_tells_the_admin_what_it_means(client, db_session, monkeypatch, _rc):
    monkeypatch.setattr(rc, "fetch_status", lambda external_id, **kw: rc.RecheckResult(rc.INACTIVE, request_made=True))
    _, opp = _signed_up(db_session)
    ck = _ck(db_session)
    assert client.post(f"{BASE}/opp-{opp.id}/source-recheck", json={}, cookies=ck).status_code == 400  # needs the confirm marker
    res = client.post(f"{BASE}/opp-{opp.id}/source-recheck", json={"confirm": True}, cookies=ck).json()["recheck"]
    assert res["status"] == "INACTIVE" and res["saved"] is True and res["availability"]["state"] == "UNAVAILABLE"
    db_session.refresh(opp)
    assert opp.listing_status == "INACTIVE" and opp.room_availability == "UNAVAILABLE"
    entry = next(i for i in client.get(BASE, cookies=ck).json()["interests"] if i["key"] == f"opp-{opp.id}")
    assert entry["availability"]["state"] == "UNAVAILABLE"  # still listed, so the customer can be told


def test_the_customer_of_a_withdrawn_room_is_told_it_is_gone_not_that_the_owner_cannot_be_reached(client, db_session, monkeypatch, _rc):
    monkeypatch.setattr(rc, "fetch_status", lambda external_id, **kw: rc.RecheckResult(rc.INACTIVE, request_made=True))
    _, opp = _signed_up(db_session)
    ck = _ck(db_session)
    client.post(f"{BASE}/opp-{opp.id}/source-recheck", json={"confirm": True}, cookies=ck)
    msg = client.get(f"{BASE}/opp-{opp.id}/unreachable-preview", cookies=ck).json()
    text = " ".join([msg["heading"], *msg["body_lines"]]).lower()
    assert msg["heading"] == "This room is no longer available" and "removed it" in text and "nothing about you was shared" in text
    assert "contact details for the owner" not in text


def test_an_active_answer_refreshes_last_seen_and_confirms_nothing(client, db_session, monkeypatch, _rc):
    from datetime import datetime, timezone

    seen = datetime(2026, 12, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(rc, "fetch_status", lambda external_id, **kw: rc.RecheckResult(rc.ACTIVE, request_made=True, last_seen_at=seen))
    _, opp = _signed_up(db_session)
    res = client.post(f"{BASE}/opp-{opp.id}/source-recheck", json={"confirm": True}, cookies=_ck(db_session)).json()["recheck"]
    assert res["status"] == "ACTIVE" and res["availability"]["state"] == "ADVERTISED"  # still only advertised
    assert "last saw it active on 2026-12-01" in res["availability"]["text"] and "owner still has to confirm" in res["text"]


def test_a_signed_out_customers_room_is_purged_from_the_stored_search_when_the_source_withdrew_it(client, db_session, monkeypatch, _rc):
    monkeypatch.setattr(rc, "fetch_status", lambda external_id, **kw: rc.RecheckResult(rc.INACTIVE, request_made=True))
    _pending(db_session, "lead@example.test", i=4)
    ck = _ck(db_session)
    key = next(i["key"] for i in client.get(BASE, cookies=ck).json()["interests"] if i["stage"] == "WAITING_SIGNUP")
    res = client.post(f"{BASE}/{key}/source-recheck", json={"confirm": True}, cookies=ck).json()["recheck"]
    assert res["status"] == "INACTIVE" and res["saved"] is False and res["availability"]["state"] == "UNAVAILABLE"


def test_a_source_that_does_not_recognise_the_id_changes_nothing_and_takes_nothing_down(client, db_session, monkeypatch, _rc):
    monkeypatch.setattr(rc, "fetch_status", lambda external_id, **kw: rc.RecheckResult(rc.NOT_FOUND, request_made=True))
    _, opp = _signed_up(db_session)
    ck = _ck(db_session)
    res = client.post(f"{BASE}/opp-{opp.id}/source-recheck", json={"confirm": True}, cookies=ck).json()["recheck"]
    assert res["status"] == "NOT_FOUND" and "nothing was changed" in res["text"] and res["availability"]["state"] == "ADVERTISED"
    db_session.refresh(opp)
    assert opp.listing_status != "INACTIVE" and opp.status != "BLOCKED"


def test_the_recheck_is_admin_only(client, db_session):
    _, opp = _signed_up(db_session)
    assert client.post(f"{BASE}/opp-{opp.id}/source-recheck", json={"confirm": True}).status_code == 401
