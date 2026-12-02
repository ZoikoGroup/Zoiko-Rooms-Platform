"""Super-admin registry management, plus the pure helpers that read search hits from approved
websites. No internet-search provider is configured (none is named in the ZR docs), so the old
provider-driven search tests were removed with the providers."""

from __future__ import annotations

import pytest

from app.models.external_search import SourceRightRegistry
from app.services import external_providers
from app.services import source_rights_registry as srr_mod
from app.services.source_rights_registry import registry
from tests.conftest import _make_admin, _make_user, auth_admin_cookie

pytestmark = pytest.mark.usefixtures("external_activated")


@pytest.fixture(autouse=True)
def _reset():
    registry._cache = None
    external_providers.clear_cache()
    yield
    registry._cache = None
    external_providers.clear_cache()


# -- registry admin ----------------------------------------------------------------

URL = "/api/admin/external-search/registry/{sid}"
BODY = {
    "source_name_internal": "Approved Agent Ltd",
    "acquisition_mode": "PUBLIC_FETCH",
    "status": "ACTIVE",
    "territories": ["GB"],
    "legal_approved": True,
    "security_approved": True,
    "permitted_fields": ["approx_location"],
    "display_permitted": True,
    "masking_permitted": True,
    "site_domain": "approved-agent.co.uk",
}


def test_super_admin_can_create_and_activate_a_source(client, db_session):
    admin = _make_admin(db_session, role="super_admin")
    res = client.put(URL.format(sid="approved_agent"), json=BODY, cookies=auth_admin_cookie(admin))
    assert res.status_code == 200, res.text
    row = db_session.query(SourceRightRegistry).filter_by(source_id="approved_agent").one()
    assert row.status == "ACTIVE" and row.terms_reviewed_at is not None


@pytest.mark.parametrize("change,expected", [
    ({"legal_approved": False}, 422),           # ACTIVE without approval
    ({"site_domain": None}, 422),               # PUBLIC_FETCH without a site
    ({"site_domain": "Bad Domain!"}, 422),
    ({"feed_url": "http://10.0.0.1/feed"}, 422),
    ({"feed_credential_env": "lower"}, 422),
])
def test_registry_validation(client, db_session, change, expected):
    admin = _make_admin(db_session, role="super_admin")
    res = client.put(URL.format(sid="approved_agent"), json={**BODY, **change}, cookies=auth_admin_cookie(admin))
    assert res.status_code == expected


def test_registry_change_needs_super_admin(client, db_session):
    admin = _make_admin(db_session, role="admin")
    res = client.put(URL.format(sid="approved_agent"), json=BODY, cookies=auth_admin_cookie(admin))
    assert res.status_code == 403



@pytest.mark.parametrize("url,text,kept", [
    ("https://property.jll.co.uk/listings/cotton-house", "Cotton House - Flex office For Rent | JLL", False),
    ("https://property.jll.co.uk/rent-office/office-rent-manchester", "Offices in Manchester", False),
    ("https://www.hunters.com/properties-for-sale/4-bedrooms-house", "4 bedrooms House for Sale in Worsley", False),
    ("https://www.camdenliving.com/blog/live-where-you-work", "Live/work apartments", False),
    ("https://www.bridgfords.co.uk/greater-manchester/manchester/lettings", "1 bedroom flat to rent", True),
    ("https://zolostays.com/single-room-for-rent-in-bangalore", "Rooms near your office in Manyata", True),
])
def test_web_hits_skip_sales_offices_and_articles(url, text, kept):
    domains = ["jll.co.uk", "hunters.com", "camdenliving.com", "bridgfords.co.uk", "zolostays.com"]
    market = "IN" if "zolostays" in url else "US" if "camden" in url else "GB"
    assert (external_providers._web_hit(url, text, domains, market) is not None) is kept


@pytest.mark.parametrize("url,text,kept", [
    ("https://www.maac.com/texas/austin/a", "Studio apartments from $1,100", False),
    ("https://www.maac.com/texas/austin/b", "Studio from $2,100/mo", False),
    ("https://www.maac.com/texas/austin/c", "Photography studio to let, 600 sq ft", False),
    ("https://www.maac.com/texas/austin/d", "Retail shop for rent on Main Street", False),
    ("https://www.maac.com/shops/austin", "Shops at MAA", False),
    ("https://www.maac.com/texas/austin/e", "Tour spacious studio, 1-2 bedrooms starting at $1482", True),
    ("https://www.maac.com/texas/austin/f", "Private room in a shared house, $900 per month", True),
])
def test_web_hits_are_rooms_to_live_in_only(url, text, kept):
    assert (external_providers._web_hit(url, text, ["maac.com"], "US") is not None) is kept


@pytest.mark.parametrize("room_type,bedrooms,expected", [
    ("Retail", None, False),
    ("Studio", None, False),
    ("Office", None, False),
    ("Apartment", 0, False),       # 0 bedrooms = studio
    ("Apartment", 2, True),
    ("Single Family", None, True),
    (None, None, True),            # unknown type is not excluded
])
def test_is_home_to_live_in(room_type, bedrooms, expected):
    assert external_providers.is_home_to_live_in(room_type, bedrooms) is expected


# -- advertised rent from search snippets ---------------------------------------------

@pytest.mark.parametrize("snippet,market,expected", [
    ("TO RENT £692 P/W Bedrooms 2", "GB", {"price_minor": 69200, "currency": "GBP", "price_period": "WEEK", "room_type": "2 bedrooms"}),
    ("TO RENT £3,250 per month Bedrooms 1", "GB", {"price_minor": 325000, "currency": "GBP", "price_period": "MONTH", "room_type": "1 bedroom"}),
    ("Studio from $2,100/mo, call 555-0100", "US", {"price_minor": 210000, "currency": "USD", "price_period": "MONTH", "room_type": "Studio"}),
    ("For sale £450,000", "GB", {}),                 # no rental period -> not a rent
    ("Rent £8,000 P/W", "GB", {}),                   # implausible monthly equivalent
    ("£950 deposit", "GB", {}),
    ("$1,800 per month", "GB", {}),                  # wrong currency for the market
    # "Starting at" with no period: lowest monthly rent, flagged MONTH_FROM.
    ("MAA Onion Creek has units starting at $1051. Book a tour", "US",
     {"price_minor": 105100, "currency": "USD", "price_period": "MONTH_FROM"}),
    ("Rent starts at $2028.", "US", {"price_minor": 202800, "currency": "USD", "price_period": "MONTH_FROM"}),
    ("Private rooms from Rs. 13,689", "IN", {"price_minor": 1368900, "currency": "INR", "price_period": "MONTH_FROM"}),
    ("Houses from £450,000", "GB", {}),              # a "from" price outside rent bounds is a sale price
    # A bedroom range is kept as a range, not its upper end.
    ("pet-friendly 1-3 bedroom apartments", "US", {"room_type": "1-3 bedrooms"}),
])
def test_extract_listing_facts(snippet, market, expected):
    assert external_providers.extract_listing_facts(snippet, market) == expected


@pytest.mark.parametrize("snippet,expected_minor", [
    ("Single occupancy ₹24,999 per month", 2499900),
    ("Private room Rs. 26,058/month, 1 bed", 2605800),
    ("Premium flat INR 1,20,000 per month", 12000000),
    ("Starting ₹8,428", None),                       # no rental period
    ("yours 5,000 per month", None),                 # "rs" inside a word is not rupees
    ("Rs. 900 per month", None),                     # below plausible rent
])
def test_extract_indian_rents(snippet, expected_minor):
    facts = external_providers.extract_listing_facts(snippet, "IN")
    assert facts.get("price_minor") == expected_minor
    if expected_minor:
        assert facts["currency"] == "INR" and facts["price_period"] == "MONTH"


def test_india_is_a_recognised_market():
    assert external_providers.normalize_country("India") == "IN"
