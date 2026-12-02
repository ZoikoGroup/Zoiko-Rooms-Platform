"""Only reachable external rooms are shown: the advertiser gave an email, or the property records name an owner with a
mailing address. Owners are found with one property-records request per zip code. No real request is ever made."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings
from app.services import external_owner_lookup as owners
from app.services import external_reachability as reach
from app.services.external_candidate_gate import GateResult
from app.services.external_providers import ExternalCandidate
from app.services.source_rights_registry import registry

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
A1 = "3129 High St, Unit 9, Palmer, MA 01069"
A2 = "4116 High St, Unit 4112, Palmer, MA 01069"
A3 = "2084 Palmer Rd, Unit 0, Palmer, MA 01080"
A4 = "4458C N Bell Cir, Unit 5, Palmer, AK 99645"


def _owner_record(address, names=("Pat Example",), mailing="9 Mail St, Austin, TX 78701"):
    return {"id": address.replace(", ", ",-").replace(" ", "-"), "formattedAddress": address,
            "owner": {"names": list(names), "type": "Individual", "mailingAddress": {"formattedAddress": mailing}}}


def _thin_record(address):
    return {"id": address.replace(" ", "-"), "formattedAddress": address, "bedrooms": 2}


def _cand(address, contact=None, i=1):
    listing_id = address.replace(", ", ",-").replace(" ", "-")
    return ExternalCandidate(source_id="rentcast", external_id=listing_id, room_type="Double room", bedrooms=2,
                             exact_address=address, provider_contact=contact, region="MA")


def _gate(*privates):
    return GateResult(cards=[SimpleNamespace(source_id=getattr(p, "source_id", "other"), tag=i) for i, p in enumerate(privates)],
                      privates=list(privates), freshness=[f"fresh{i}" for i in range(len(privates))])


class Fake:
    """A stand-in for RentCast: answers each zip code with the records given, and counts the requests."""

    def __init__(self, by_zip=None, status=200):
        self.by_zip, self.status, self.calls = by_zip or {}, status, []
        self.client = httpx.Client(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={})
        return httpx.Response(200, json=self.by_zip.get(request.url.params.get("zipCode"), []))


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    registry._cache = {"rentcast": {"source_id": "rentcast", "tier": "ACTIVE", "is_active": True, "allow_direct_contact": True,
                                    "outreach_channels": ["EMAIL"], "contact_extraction_permitted": True}}
    monkeypatch.setattr(settings, "rentcast_owner_lookup_enabled", True)
    monkeypatch.setattr(settings, "rentcast_public_external_cards_enabled", True)  # ZR-EXT-DQ-001 kill switch
    monkeypatch.setattr(settings, "rentcast_api_key", "test-key")
    monkeypatch.setattr(settings, "external_require_reachable", True)
    monkeypatch.setattr(settings, "external_owner_precheck_max_requests", 3)
    monkeypatch.setattr(settings, "external_owner_cache_days", 30)
    yield
    registry._cache = None


def _ids(gate):
    return [p.external_id for p in gate.privates]


# -- when the rule applies ---------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"rentcast_owner_lookup_enabled": False}, {"rentcast_api_key": ""}, {"external_require_reachable": False},
])
def test_the_rule_does_nothing_unless_it_is_on_and_owner_lookup_works(db_session, monkeypatch, change):
    for k, v in change.items():
        monkeypatch.setattr(settings, k, v)
    fake = Fake()
    gate = _gate(_cand(A1), _cand(A2))
    out = reach.apply_reachability(db_session, gate, now=NOW, client=fake.client)
    assert out is gate and fake.calls == []  # untouched, and nothing requested


# -- reachable by the advertiser ------------------------------------------------------------------------------

def test_a_room_with_an_advertiser_email_is_kept_and_needs_no_request(db_session):
    fake = Fake()
    out = reach.apply_reachability(db_session, _gate(_cand(A1, contact="agent@example.com")), now=NOW, client=fake.client)
    assert _ids(out) == [_cand(A1).external_id] and fake.calls == []


@pytest.mark.parametrize("contact", ["+1 555 0100", "not-an-email", " ", None])
def test_a_phone_or_junk_contact_is_not_an_email(db_session, contact):
    fake = Fake({"01069": []})
    out = reach.apply_reachability(db_session, _gate(_cand(A1, contact=contact)), now=NOW, client=fake.client)
    assert out.privates == []


# -- reachable by the owner -----------------------------------------------------------------------------------

def test_an_owner_found_in_the_zip_answer_makes_the_room_reachable_and_is_kept_for_later(db_session):
    fake = Fake({"01069": [_owner_record(A1), _thin_record(A2)]})
    out = reach.apply_reachability(db_session, _gate(_cand(A1), _cand(A2)), now=NOW, client=fake.client)
    assert _ids(out) == [_cand(A1).external_id]
    assert len(fake.calls) == 1 and fake.calls[0].url.params["zipCode"] == "01069" and fake.calls[0].url.params["limit"] == "500"
    assert fake.calls[0].headers["x-api-key"] == "test-key"
    owner = owners.load_owner(db_session, owners.room_key(_cand(A1).dedupe_hash), now=NOW)
    assert owner.names == ("Pat Example",) and owner.mailing_address == "9 Mail St, Austin, TX 78701"  # the admin sees it free
    # the room whose record names no owner is remembered as "none", not asked about again
    assert owners.load_owner(db_session, owners.room_key(_cand(A2).dedupe_hash), now=NOW) is None
    assert owners._row(db_session, owners.SOURCE_ID, owners.room_key(_cand(A2).dedupe_hash)) is not None


def test_a_zip_already_checked_is_never_requested_again(db_session):
    fake = Fake({"01069": [_owner_record(A1)]})
    reach.apply_reachability(db_session, _gate(_cand(A1), _cand(A2)), now=NOW, client=fake.client)
    again = reach.apply_reachability(db_session, _gate(_cand(A1), _cand(A2)), now=NOW, client=fake.client)
    assert len(fake.calls) == 1  # the second search spent nothing
    assert _ids(again) == [_cand(A1).external_id]


def test_a_room_missing_from_the_answer_is_hidden_and_nothing_is_claimed_about_it(db_session):
    fake = Fake({"01069": [_owner_record(A1)]})  # A2's record is not in the (up to 500) answer
    out = reach.apply_reachability(db_session, _gate(_cand(A2)), now=NOW, client=fake.client)
    assert out.privates == []
    assert owners._row(db_session, owners.SOURCE_ID, owners.room_key(_cand(A2).dedupe_hash)) is None  # not "has no owner"


def test_an_owner_without_a_mailing_address_is_not_a_way_to_reach_them(db_session):
    rec = {"formattedAddress": A1, "owner": {"names": ["Pat Example"], "type": "Individual"}}
    fake = Fake({"01069": [rec]})
    assert reach.apply_reachability(db_session, _gate(_cand(A1)), now=NOW, client=fake.client).privates == []


def test_an_owner_already_stored_makes_a_room_reachable_with_no_request(db_session):
    cand = _cand(A1)
    owners._store(db_session, owners.room_key(cand.dedupe_hash), A1,
                  owners.OwnerDetails(("Pat Example",), "Individual", "9 Mail St, Austin, TX 78701", None), NOW)
    fake = Fake()
    out = reach.apply_reachability(db_session, _gate(cand), now=NOW, client=fake.client)
    assert _ids(out) == [cand.external_id] and fake.calls == []


# -- requests are few and capped -------------------------------------------------------------------------------

def test_one_request_per_zip_code_however_many_rooms_it_has(db_session):
    fake = Fake({"01069": [_owner_record(A1), _owner_record(A2)], "01080": [_owner_record(A3)], "99645": []})
    out = reach.apply_reachability(db_session, _gate(_cand(A1), _cand(A2), _cand(A3), _cand(A4)), now=NOW, client=fake.client)
    assert sorted(c.url.params["zipCode"] for c in fake.calls) == ["01069", "01080", "99645"]  # 3 zips = 3 requests
    assert len(_ids(out)) == 3


def test_a_search_never_makes_more_requests_than_the_cap(db_session, monkeypatch):
    monkeypatch.setattr(settings, "external_owner_precheck_max_requests", 1)
    fake = Fake({"01069": [_owner_record(A1)], "01080": [_owner_record(A3)]})
    out = reach.apply_reachability(db_session, _gate(_cand(A1), _cand(A3)), now=NOW, client=fake.client)
    assert len(fake.calls) == 1 and _ids(out) == [_cand(A1).external_id]  # the second zip stays unchecked, so its room is hidden
    assert not owners.zip_checked(db_session, "01080", NOW)  # ...and a later search can still check it


def test_only_rooms_that_reach_this_step_cost_anything(db_session):
    fake = Fake({"01069": [_owner_record(A1)]})
    reach.apply_reachability(db_session, _gate(_cand(A1)), now=NOW, client=fake.client)  # A3's zip is not in the gate at all
    assert [c.url.params["zipCode"] for c in fake.calls] == ["01069"]


def test_nothing_is_requested_when_the_monthly_allowance_is_used_up(db_session, monkeypatch):
    monkeypatch.setattr("app.services.source_budget.try_consume", lambda *a, **k: False)
    fake = Fake({"01069": [_owner_record(A1)]})
    out = reach.apply_reachability(db_session, _gate(_cand(A1)), now=NOW, client=fake.client)
    assert fake.calls == [] and out.privates == []
    assert not owners.zip_checked(db_session, "01069", NOW)  # not marked, so it is retried once there is allowance


def test_a_failed_request_hides_the_rooms_stores_nothing_and_is_retried_later(db_session):
    fake = Fake(status=500)
    out = reach.apply_reachability(db_session, _gate(_cand(A1)), now=NOW, client=fake.client)
    assert out.privates == [] and not owners.zip_checked(db_session, "01069", NOW)
    assert owners._row(db_session, owners.SOURCE_ID, owners.room_key(_cand(A1).dedupe_hash)) is None


def test_source_rights_can_stop_the_check(db_session):
    registry._cache = {"rentcast": {"source_id": "rentcast", "tier": "ACTIVE", "is_active": True, "kill_switch": True,
                                    "contact_extraction_permitted": True}}
    fake = Fake({"01069": [_owner_record(A1)]})
    assert reach.apply_reachability(db_session, _gate(_cand(A1)), now=NOW, client=fake.client).privates == [] and fake.calls == []


# -- what is left ----------------------------------------------------------------------------------------------

def test_cards_records_and_labels_stay_paired_and_the_reason_is_recorded(db_session):
    fake = Fake({"01069": [_owner_record(A2)]})
    gate = _gate(_cand(A1), _cand(A2, i=2), _cand(A3, contact="agent@example.com"))
    out = reach.apply_reachability(db_session, gate, now=NOW, client=fake.client)
    assert _ids(out) == [_cand(A2).external_id, _cand(A3).external_id]
    assert [c.tag for c in out.cards] == [1, 2] and out.freshness == ["fresh1", "fresh2"]
    assert out.dropped == [("rentcast", reach.NOT_REACHABLE)]
    assert len(gate.privates) == 3  # the input is not changed


def test_other_sources_and_placeholder_cards_are_left_alone(db_session):
    other = ExternalCandidate(source_id="domain_au", external_id="d1", exact_address="1 Some St, Sydney NSW 2000")
    fake = Fake()
    gate = GateResult(cards=[SimpleNamespace(source_id="domain_au"), SimpleNamespace(source_id="demo")],
                      privates=[other, None], freshness=["a", "b"])
    out = reach.apply_reachability(db_session, gate, now=NOW, client=fake.client)
    assert len(out.cards) == 2 and fake.calls == []


# -- matching a room to its property record --------------------------------------------------------------------

@pytest.mark.parametrize("listing,record", [
    ("10830 Stone Canyon Rd, # 2209, Dallas, TX 75230", "10830 Stone Canyon Rd, Apt 2209, Dallas, TX 75230"),
    ("3604 Cedar Springs Rd, Apt 417, Dallas, TX 75219", "3604 Cedar Springs Rd, Unit 417, Dallas, TX 75219"),
    ("5500 Grand Lake Dr, San Antonio, TX 78244", "5500 GRAND LAKE DR, San Antonio, TX 78244"),
])
def test_the_same_address_matches_whatever_the_unit_is_called(listing, record):
    assert owners.match_record([{"formattedAddress": record}], listing) == {"formattedAddress": record}


@pytest.mark.parametrize("record", [
    "3129 High St, Unit 90, Palmer, MA 01069",   # another unit
    "3129 High St, Unit 9, Palmer, MA 01080",    # another zip
    "3127 High St, Unit 9, Palmer, MA 01069",    # another house
    "",
])
def test_a_different_unit_house_or_zip_never_matches(record):
    assert owners.match_record([{"formattedAddress": record}], A1) is None


def test_a_record_can_be_matched_by_its_id_when_it_has_no_address_text():
    listing_id = "3129-High-St,-Unit-9,-Palmer,-MA-01069"
    assert owners.match_record([{"id": "3129-High-St,-Unit-9,-Palmer,-MA-01069"}], A1, listing_id) is not None
    assert owners.match_record([{"id": "3129-High-St,-Unit-90,-Palmer,-MA-01069"}], A1, listing_id) is None


def test_zip_and_key_helpers():
    assert owners.zip_of("1 A St, Palmer, MA 01069") == "01069" and owners.zip_of("1 A St, Palmer, MA 01069-1234") == "01069"
    assert owners.zip_of("no zip here") is None and owners.zip_of(None) is None
    assert owners.address_key("12 Main St., Apt. #4B") == "12 main st 4b"


def test_fetch_zip_refuses_a_malformed_zip_without_a_request(db_session):
    fake = Fake()
    assert owners.fetch_zip(db_session, "abc", client=fake.client, now=NOW) is None
    assert owners.fetch_zip(db_session, "1234", client=fake.client, now=NOW) is None
    assert fake.calls == []


# -- through the real website search ---------------------------------------------------------------------------

@pytest.mark.parametrize("contact_rights", [True, False])
def test_the_website_search_shows_only_reachable_rooms_and_a_repeat_search_costs_nothing(client, db_session, monkeypatch, contact_rights):
    from app.models.external_search import SourceRightRegistry
    from app.services import external_providers as ep
    from app.services import external_setup as setup
    from tests.test_external_setup import WHO, _load_registry_from

    def room(address, days, contact=None):
        listing = address.replace(", ", ",-").replace(" ", "-")
        return ep.ExternalCandidate(source_id="rentcast", external_id=listing, city="Palmer", region="MA", country="US",
                                    room_type="Double room", bedrooms=1, advertised_price_minor=150000, currency="USD",
                                    price_period="MONTH", exact_address=address, days_on_market=days, provider_contact=contact)

    rooms = [
        room(A1, 5, contact="agent@example.com"),  # reachable: the advertiser gave an email
        room(A2, 5),                               # reachable: the property record names an owner
        room(A3, 5),                               # not reachable: the record names no owner
        room("1139 Thorndike St, Apt 4, Palmer, MA 01009", 90, contact="old@example.com"),  # too old: never even checked
    ]

    class FakeRentCast:
        source_id, countries, url = "rentcast", frozenset({"US"}), "https://api.rentcast.io/v1/listings"

        def configured(self):
            return True

        def search(self, client, *, city, limit):
            return list(rooms)

    zips: list[str] = []
    answers = {"01069": [_owner_record(A2)], "01080": [_thin_record(A3)]}
    real_client = httpx.Client

    def handler(request):
        zips.append(request.url.params.get("zipCode"))
        return httpx.Response(200, json=answers.get(request.url.params.get("zipCode"), []))

    monkeypatch.setattr("app.services.external_owner_lookup.httpx.Client", lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setitem(ep.PROVIDERS, "rentcast", FakeRentCast())
    monkeypatch.setattr(settings, "public_room_search_rate_limit_max", 1000)
    ep.clear_cache()
    setup.ensure_sources(db_session)
    setup.enable_source(db_session, "rentcast", approved_by=WHO)
    setup.enable_market(db_session, "US", approved_by=WHO)
    setup.enable_flags(db_session, approved_by=WHO)
    row = db_session.query(SourceRightRegistry).filter_by(source_id="rentcast").one()
    row.contact_extraction_permitted = contact_rights  # RentCast is approved to show rooms; may we also use contacts?
    row.outreach_permitted, row.outreach_channels = contact_rights, ["EMAIL"]
    db_session.flush()
    _load_registry_from(db_session)

    first = client.post("/api/public/rooms/search", json={"city": "Palmer", "country": "US"}).json()
    if not contact_rights:
        # Without the right to use contact details nothing can be reached, so nothing is shown and nothing is requested.
        assert first["external_matches"] == [] and zips == []
        return
    assert len(first["external_matches"]) == 2 and len(first["external_handles"]) == 2 and len(first["external_refs"]) == 2, {
        k: first.get(k) for k in ("state", "search_route", "external_search_status", "message_code")}
    assert sorted(zips) == ["01069", "01080"]  # one request per zip of a room that was otherwise shown; the old room's zip was never asked
    text = str(first)
    for private in ("Pat Example", "9 Mail St", "agent@example.com", "old@example.com", "Thorndike"):
        assert private not in text  # no owner, contact or address reaches the page

    ep.clear_cache()
    second = client.post("/api/public/rooms/search", json={"city": "Palmer", "country": "US"}).json()
    assert len(second["external_matches"]) == 2 and sorted(zips) == ["01069", "01080"]  # nothing more was requested