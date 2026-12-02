"""Licensed listing APIs for external discovery (ZR-AI-SEARCH-001 Section 6.1
Tier B: "Licensed search/data API -- use within provider terms").

Each adapter only knows how to call one provider and turn its response into
``ExternalCandidate`` records. Whether a provider may be called, displayed or
used for outreach is decided elsewhere and fails closed:

* an API key in settings only makes the adapter callable;
* the orchestrator calls it only when the source's Source Rights Registry row
  is ACTIVE + legal + security approved, external.search_fallback is on, and
  the broker's rights + SSRF gate passes for the configured URL;
* candidates become consumer cards only when the registry permits masked
  display, and only with the fields the registry permits.

Raw responses never leave this module: candidates carry the minimum fields
(Section 6.3), and source URL / exact address / provider contact are kept in
server-side-only attributes that the orchestrator encrypts at rest.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Protocol

import httpx

from app.core.config import settings
from app.services import source_budget
from app.services.source_health import health as source_health, parse_retry_after

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExternalCandidate:
    source_id: str
    external_id: str
    city: str | None = None
    region: str | None = None
    country: str | None = None
    room_type: str | None = None
    bedrooms: int | None = None
    advertised_price_minor: int | None = None
    currency: str | None = None
    price_period: str | None = None  # MONTH | WEEK
    # Server-side only: never put on a card or sent to the LLM.
    source_url: str | None = None
    exact_address: str | None = None
    provider_name: str | None = None
    provider_contact: str | None = None
    # Whose contact it is: LISTING_OFFICE (an agency) or LISTING_AGENT (a named person). None = unknown (ZR-EXT-OC-002 SS4).
    provider_contact_kind: str | None = None
    # Room facts the website card may show (never identify the owner or the exact place).
    bathrooms: float | None = None
    square_feet: int | None = None
    year_built: int | None = None
    days_on_market: int | None = None
    image_urls: tuple[str, ...] = ()
    # The source's own coordinates: a claim, used only to cross-check a geocode (ZR-EXT-DQ-001 SS7.1).
    latitude: float | None = None
    longitude: float | None = None
    # Set only on a room reused from the database cache: when its source was really asked.
    fetched_at: str | None = None

    @property
    def dedupe_hash(self) -> str:
        return hashlib.sha256(f"{self.source_id}:{self.external_id}".encode()).hexdigest()

    @property
    def rent_monthly(self) -> int | None:
        """Whole-unit monthly figure for the card's advertised price."""
        if self.advertised_price_minor is None:
            return None
        amount = self.advertised_price_minor / 100
        if self.price_period == "WEEK":
            amount = amount * 52 / 12
        return int(round(amount))


class ListingProvider(Protocol):
    source_id: str
    countries: frozenset[str]

    @property
    def url(self) -> str: ...

    def configured(self) -> bool: ...

    def search(self, client: httpx.Client, *, city: str, limit: int) -> list[ExternalCandidate]: ...


# Country names a user (or the assistant) may type, mapped to ISO alpha-2.
_COUNTRY_ALIASES = {
    "US": "US", "USA": "US", "U.S.": "US", "U.S.A.": "US", "AMERICA": "US",
    "UNITED STATES": "US", "UNITED STATES OF AMERICA": "US",
    "GB": "GB", "UK": "GB", "U.K.": "GB", "GBR": "GB", "UNITED KINGDOM": "GB",
    "GREAT BRITAIN": "GB", "BRITAIN": "GB", "ENGLAND": "GB", "SCOTLAND": "GB",
    "WALES": "GB", "NORTHERN IRELAND": "GB",
    "AU": "AU", "AUS": "AU", "AUSTRALIA": "AU",
    "NZ": "NZ", "NZL": "NZ", "NEW ZEALAND": "NZ", "AOTEAROA": "NZ",
    "IN": "IN", "IND": "IN", "INDIA": "IN", "BHARAT": "IN",
}


# Section 6.3: source text is untrusted. Labels (room type, city, region) are
# kept only when they look like a plain label -- letters, spaces and a few
# separators, short, and with no instruction-like or link-like content.
_LABEL = re.compile(r"^[\w][\w .,'()/&-]{0,59}$", re.UNICODE)
_INJECTION = re.compile(
    r"\b(?:ignore|disregard|instruction|instructions|system|prompt|assistant|override|print|http|www)\b",
    re.IGNORECASE,
)


def clean_label(value: object) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text or not _LABEL.match(text) or _INJECTION.search(text):
        return None
    return text


def normalize_country(country: str | None) -> str | None:
    if not country:
        return None
    return _COUNTRY_ALIASES.get(country.strip().upper())


def _price_minor(value: Any) -> int | None:
    try:
        return int(round(float(value) * 100)) if value is not None else None
    except (TypeError, ValueError):
        return None


def _number(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _whole(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None and number >= 0 else None


def _contact_kind(agent: dict[str, Any] | None, office: dict[str, Any] | None) -> str | None:
    """Which party supplied the contact ``_first_contact`` returns for these (agent first, then office)."""
    for party, kind in ((agent, "LISTING_AGENT"), (office, "LISTING_OFFICE")):
        if party and (party.get("email") or party.get("phone")):
            return kind
    return None


def _first_contact(*parties: dict[str, Any] | None) -> str | None:
    for party in parties:
        if not party:
            continue
        for key in ("email", "phone"):
            if party.get(key):
                return str(party[key])
    return None


class RentCastProvider:
    """RentCast long-term rental listings (US only). Free plan: 50 requests a
    month, so results are cached per the source's registry TTL."""

    source_id = "rentcast"
    countries = frozenset({"US"})

    @property
    def url(self) -> str:
        return settings.rentcast_api_url

    def configured(self) -> bool:
        return bool(settings.rentcast_api_key)

    def _candidates(self, rows: Any) -> list[ExternalCandidate]:
        out: list[ExternalCandidate] = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            out.append(
                ExternalCandidate(
                    source_id=self.source_id,
                    external_id=str(row["id"]),
                    city=clean_label(row.get("city")),
                    region=clean_label(row.get("state")),
                    country="US",
                    room_type=clean_label(row.get("propertyType")),
                    bedrooms=row.get("bedrooms"),
                    advertised_price_minor=_price_minor(row.get("price")),
                    currency="USD",
                    price_period="MONTH",
                    exact_address=row.get("formattedAddress"),
                    provider_name=(row.get("listingAgent") or {}).get("name")
                    or (row.get("listingOffice") or {}).get("name"),
                    provider_contact=_first_contact(row.get("listingAgent"), row.get("listingOffice")),
                    provider_contact_kind=_contact_kind(row.get("listingAgent"), row.get("listingOffice")),
                    bathrooms=_number(row.get("bathrooms")),
                    square_feet=_whole(row.get("squareFootage")),
                    year_built=_whole(row.get("yearBuilt")),
                    days_on_market=_whole(row.get("daysOnMarket")),
                    latitude=_coordinate(row.get("latitude")),
                    longitude=_coordinate(row.get("longitude")),
                    # RentCast sends no photos; a hand-entered row may list https image links.
                    image_urls=tuple(
                        u for u in (row.get("photoUrls") or []) if isinstance(u, str) and u.startswith("https://")
                    )[:6],
                )
            )
        return out

    def search(self, client: httpx.Client, *, city: str, limit: int) -> list[ExternalCandidate]:
        from app.services.external_search_region import search_region

        params: dict[str, Any] = {"city": city, "status": "Active", "limit": limit}
        region = search_region.get()
        if region:
            params["state"] = region  # a city name is not unique (Birmingham MI / AL): the source takes a state
        if settings.external_max_days_on_market > 0:
            # Only listings advertised within the window, so a search does not spend its slots on adverts that are
            # hundreds of days old and would be hidden anyway.
            params["daysOld"] = f"1-{settings.external_max_days_on_market}"
        res = client.get(
            self.url,
            params=params,
            headers={"X-Api-Key": settings.rentcast_api_key, "Accept": "application/json"},
        )
        res.raise_for_status()
        rows = res.json()
        from app.services import certification_runtime

        # ZR-EXT-GATE-003: report the raw field names (schema drift) and whether the page was full (completeness).
        certification_runtime.note_fetch(
            self.source_id, {k for r in rows if isinstance(r, dict) for k in r},
            rows=len(rows) if isinstance(rows, list) else 0, limit=limit,
        )
        return self._candidates(rows)

    def manual_search(self, *, city: str, limit: int) -> list[ExternalCandidate]:
        """Listings typed by hand into ``settings.rentcast_manual_file`` (same shape as a RentCast
        row). Makes no request, so it uses none of the monthly allowance."""
        try:
            with open(settings.rentcast_manual_file, encoding="utf-8") as fh:
                rows = json.load(fh)
        except (OSError, ValueError):
            logger.warning("RentCast manual listings file could not be read: %s", settings.rentcast_manual_file)
            return []
        wanted = city.strip().lower()
        rows = [r for r in rows if isinstance(r, dict) and str(r.get("city", "")).strip().lower() == wanted]
        return self._candidates(rows)[:limit]


class DomainProvider:
    """Domain residential rental listings (Australia). Domain's API terms
    require attribution and a way to view the original listing, so the
    registry row should keep masked display off; listings are then only
    registered internally (Section 15.4 register_internal_opportunity)."""

    source_id = "domain_au"
    countries = frozenset({"AU"})

    @property
    def url(self) -> str:
        return settings.domain_api_url

    def configured(self) -> bool:
        return bool(settings.domain_api_key)

    def search(self, client: httpx.Client, *, city: str, limit: int) -> list[ExternalCandidate]:
        res = client.post(
            self.url,
            json={
                "listingType": "Rent",
                "pageSize": limit,
                "locations": [{"suburb": city, "includeSurroundingSuburbs": False}],
            },
            headers={"X-Api-Key": settings.domain_api_key, "Accept": "application/json"},
        )
        res.raise_for_status()
        rows = res.json()
        out: list[ExternalCandidate] = []
        for item in rows if isinstance(rows, list) else []:
            listing = item.get("listing") or {}
            if not listing.get("id"):
                continue
            details = listing.get("propertyDetails") or {}
            advertiser = listing.get("advertiser") or {}
            contacts = advertiser.get("contacts") or []
            slug = listing.get("listingSlug")
            out.append(
                ExternalCandidate(
                    source_id=self.source_id,
                    external_id=str(listing["id"]),
                    city=clean_label(details.get("suburb")),
                    region=clean_label(details.get("state")),
                    country="AU",
                    room_type=clean_label(details.get("propertyType")),
                    bedrooms=details.get("bedrooms"),
                    advertised_price_minor=_price_minor((listing.get("priceDetails") or {}).get("price")),
                    currency="AUD",
                    price_period="WEEK",
                    source_url=f"https://www.domain.com.au/{slug}" if slug else None,
                    exact_address=details.get("displayableAddress"),
                    provider_name=advertiser.get("name"),
                    provider_contact=_first_contact(*(c for c in contacts if isinstance(c, dict))),
                )
            )
        return out


class TradeMeProvider:
    """Trade Me Flatmates search (New Zealand), ZR-EXT-API-001 SS4.7:
    ``GET https://api.trademe.co.nz/v1/Search/Flatmates.json``.

    A flatmates advert is a room in a shared home, so it is room-level inventory. Trade Me's
    standard terms restrict marketing, copying, combining and resupply, so the registry
    refuses to enable this source without a recorded written exception (SR-20). Trade Me does
    not publish the advertiser's contact, so none is ever set.

    The field mapping follows Trade Me's published response shape but has NOT been checked
    against a live response: the spec requires real sample records before this goes live.
    """

    source_id = "trademe_nz"
    countries = frozenset({"NZ"})

    @property
    def url(self) -> str:
        return settings.trademe_api_url

    def configured(self) -> bool:
        return bool(settings.trademe_consumer_key and settings.trademe_consumer_secret)

    def _auth(self) -> str:
        # OAuth 1.0a PLAINTEXT, application-only (no user token): signature is "<secret>&".
        return (
            f'OAuth oauth_consumer_key="{settings.trademe_consumer_key}", '
            f'oauth_signature_method="PLAINTEXT", oauth_signature="{settings.trademe_consumer_secret}&"'
        )

    def search(self, client: httpx.Client, *, city: str, limit: int) -> list[ExternalCandidate]:
        res = client.get(
            self.url,
            params={"search_string": city, "rows": limit},
            headers={"Authorization": self._auth(), "Accept": "application/json"},
        )
        res.raise_for_status()
        body = res.json()
        rows = body.get("List") if isinstance(body, dict) else None
        out: list[ExternalCandidate] = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or not row.get("ListingId"):
                continue
            listing_id = str(row["ListingId"])
            out.append(
                ExternalCandidate(
                    source_id=self.source_id,
                    external_id=listing_id,
                    city=clean_label(row.get("Suburb")) or clean_label(row.get("Region")),
                    region=clean_label(row.get("Region")),
                    country="NZ",
                    room_type="Room in shared home",
                    advertised_price_minor=_price_minor(row.get("RentPerWeek")),
                    currency="NZD",
                    price_period="WEEK",
                    source_url=f"https://www.trademe.co.nz/{listing_id}",
                )
            )
        return out


PROVIDERS: dict[str, ListingProvider] = {
    p.source_id: p for p in (RentCastProvider(), DomainProvider(), TradeMeProvider())
}

# Per-process result cache: (source_id, city) -> (expires_at, candidates).
# Bounded by the source's registry cache_ttl_seconds (Section 6.3 refresh/expire).
_cache: dict[tuple[str, str], tuple[float, list[ExternalCandidate]]] = {}


def _coordinate(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def monthly_cap(source_id: str) -> int:
    return settings.rentcast_monthly_request_cap if source_id == "rentcast" else 0


def _scope(source_id: str, city: str) -> str:
    """What a stored result is keyed by: the city plus the state hint and recency window that shaped the source's
    answer. A result fetched for "Birmingham" with no window is not reused for "Birmingham, MI" within 60 days."""
    if source_id != "rentcast":
        return city
    from app.services.external_search_region import search_region

    region = search_region.get()
    days = settings.external_max_days_on_market
    return f"{city.strip()}{', ' + region if region else ''}{' |d' + str(days) if days > 0 else ''}"


def fetch_candidates(
    provider: ListingProvider, *, city: str, limit: int, ttl_seconds: int
) -> list[ExternalCandidate]:
    """Call one provider (or reuse a fresh cached result). Network or
    provider errors return no candidates rather than failing the search."""
    # Hand-entered listings (RENTCAST_MANUAL_MODE): read from a file, no request, no budget used.
    manual = getattr(provider, "manual_search", None)
    if manual is not None and settings.rentcast_manual_mode:
        return manual(city=city, limit=limit)
    scope = _scope(provider.source_id, city)
    key = (provider.source_id, scope.strip().lower())
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and hit[0] > now:
        return hit[1][:limit]
    # A copy kept in the database by an earlier search (survives restarts, shared by all visitors).
    from app.services import external_listing_store

    stored = external_listing_store.reuse(provider.source_id, scope, limit)
    if stored is not None:
        return stored
    # ZR-EXT-API-001 SR-18: an open breaker (repeated failures or a 429) means no call and
    # no candidates, never invented availability.
    if not source_health.allow(provider.source_id):
        return []
    # A source that bills past a free allowance is never called beyond the monthly cap.
    if not source_budget.try_consume(provider.source_id, monthly_cap(provider.source_id)):
        return []
    try:
        with httpx.Client(
            timeout=settings.external_listing_timeout_seconds, follow_redirects=False
        ) as client:
            candidates = provider.search(client, city=city, limit=limit)
    except httpx.HTTPStatusError as exc:
        source_health.record_failure(
            provider.source_id,
            status_code=exc.response.status_code,
            retry_after=parse_retry_after(exc.response.headers.get("Retry-After")),
        )
        logger.warning("external listing provider %s failed: HTTP %s", provider.source_id, exc.response.status_code)
        return []
    except (httpx.HTTPError, ValueError) as exc:
        source_health.record_failure(provider.source_id)
        logger.warning("external listing provider %s failed: %s", provider.source_id, type(exc).__name__)
        return []
    source_health.record_success(provider.source_id)
    # Stamp when the source was really asked, so every later view (from memory or the database) says so
    # instead of claiming it was checked just now.
    asked_at = datetime.now(timezone.utc).isoformat()
    candidates = [replace(c, fetched_at=asked_at) for c in candidates]
    external_listing_store.remember(provider.source_id, scope, candidates)
    if ttl_seconds > 0:
        _cache[key] = (now + ttl_seconds, candidates)
    return candidates[:limit]


def forget(source_id: str, external_id: str) -> None:
    """Drop one withdrawn listing from the in-memory result cache."""
    for key, (expires, rows) in list(_cache.items()):
        if key[0] == source_id:
            _cache[key] = (expires, [c for c in rows if c.external_id != external_id])


def clear_cache() -> None:
    _cache.clear()
    _web_cache.clear()


# -- Reading search hits from approved websites (no provider is configured) ------

COUNTRY_NAMES = {"GB": "UK", "US": "USA", "AU": "Australia", "IN": "India", "NZ": "New Zealand"}


@dataclass(frozen=True)
class WebHit:
    """One search result on an approved website. The URL is kept (encrypted
    later) plus, at most, an advertised rent and bedroom count parsed out of
    the snippet. The snippet text itself is discarded: it is untrusted, can
    carry contact details or instructions, and would let a renter find the
    source."""

    domain: str
    url: str
    price_minor: int | None = None
    currency: str | None = None
    price_period: str | None = None
    room_type: str | None = None


# Market -> (regex for its currency marker, ISO currency).
_MARKET_CURRENCY = {
    "GB": (r"£", "GBP"),
    "US": (r"\$", "USD"),
    "IN": (r"₹|\brs\.?|\binr\b", "INR"),
}
_PERIOD_WORDS = {
    "WEEK": r"p\s?/\s?w|p\.?w\.?|per\s+week|/\s?w(?:ee)?k|a\s+week|weekly",
    "MONTH": r"p\s?/\s?m|p\.?c\.?m\.?|per\s+(?:calendar\s+)?month|/\s?mo(?:nth)?|a\s+month|monthly|onwards\s*/\s*month",
}
_BEDROOMS = re.compile(r"\b(?:bedrooms?\s*[:\-]?\s*(\d{1,2})|(\d{1,2})\s*-?\s*bed(?:room)?s?)\b", re.IGNORECASE)
_BEDROOM_RANGE = re.compile(r"\b(\d)\s*[-–]\s*(\d)\s*-?\s*bed(?:room)?s?\b", re.IGNORECASE)
_STUDIO = re.compile(r"\bstudio\b", re.IGNORECASE)
# "Starting at $1,051", "rent from £850", "from ₹9,396": the lowest advertised
# rent, with no period stated. Recorded as MONTH_FROM and shown as "from".
_FROM_WORDS = r"(?:starting\s+(?:at|from)|starts?\s+(?:at|from)|(?:base\s+)?rents?\s+(?:starts?\s+)?(?:at|from)|from)"
# Zoiko Rooms only lists rooms to live in. Search hits that are anything else
# are dropped: sales, offices, shops and other commercial space, work studios,
# studio flats, or editorial pages. Matched against title + snippet text,
# where "office" alone is too common ("near your office") to count.
_NON_RENTAL_TEXT = re.compile(
    r"\bfor\s+sale\b|\b(?:flex|serviced|shared)\s+offices?\b|\boffices?\s+(?:space|suites?|to\s+let|for\s+rent)\b"
    r"|\bcommercial\s+(?:propert(?:y|ies)|space|units?)\b|\bco-?working\b|\bwarehouses?\b|\bgodowns?\b"
    r"|\bindustrial\s+units?\b|\bretail\s+(?:space|units?|shops?)\b|\bshowrooms?\b"
    r"|\bshops?\s+(?:for\s+rent|to\s+(?:let|rent))\b|\b(?:shop|salon|restaurant|kiosk)\s+space\b"
    r"|\b(?:photo(?:graphy)?|dance|yoga|recording|music|art|film|podcast|fitness|pilates|tattoo)\s+studios?\b"
    r"|\bstudio\s+(?:flats?|apartments?|apts?|units?|homes?)\b|\bstudios?\s+(?:for\s+rent|to\s+(?:let|rent))\b",
    re.IGNORECASE,
)
_NON_RENTAL_PATH = re.compile(
    r"/(?:blog|news|insights?|for-sale|properties-for-sale|sales?|commercial|rent-office|offices?|shops?"
    r"|retail|studios?|studio-(?:flats?|apartments?))(?:/|-|$)",
    re.IGNORECASE,
)
# A provider's own property-type label ("Retail", "Studio", "Office") that is
# not a room to live in. Labels are short, so single words are safe here.
_NOT_A_HOME_LABEL = re.compile(
    r"\b(?:studios?|shops?|retail|showrooms?|salons?|restaurants?|caf[eé]s?|kiosks?|offices?|commercial"
    r"|co-?working|warehouses?|godowns?|industrial|land|parking|garages?|storage|hotel)\b",
    re.IGNORECASE,
)


def is_home_to_live_in(room_type: str | None, bedrooms: int | None = None) -> bool:
    """False for studios (flats or work studios), shops and other commercial
    space; True otherwise, including when the type is unknown."""
    if bedrooms is not None and bedrooms == 0:
        return False  # 0 bedrooms = studio
    return not (room_type and _NOT_A_HOME_LABEL.search(room_type))
# Plausible monthly rent bounds (whole units) per market; anything outside is
# treated as not-a-rent (sale price, deposit, typo).
_MONTHLY_BOUNDS = {"GB": (150, 20000), "US": (300, 25000), "IN": (2000, 500000)}


def extract_listing_facts(snippet: str, market: str) -> dict[str, Any]:
    """Pull an advertised rent and a bedroom count out of untrusted search
    snippet text. A price counts only with an explicit rental period, in the
    market's own currency, within plausible bounds; otherwise no price.
    Nothing else from the text is returned."""
    facts: dict[str, Any] = {}
    if not snippet or market not in _MARKET_CURRENCY:
        return facts
    symbol, currency = _MARKET_CURRENCY[market]
    for period, words in _PERIOD_WORDS.items():
        pattern = re.compile(
            # Amounts: 1,275 / 26,058 / Indian lakh style 1,20,000 / plain 950.
            rf"(?:{symbol})\s?(\d{{1,3}}(?:,\d{{2,3}})+|\d{{2,6}})(?:\.\d{{2}})?\s*(?:{words})",
            re.IGNORECASE,
        )
        match = pattern.search(snippet)
        if not match:
            continue
        amount = int(match.group(1).replace(",", ""))
        monthly = amount * 52 / 12 if period == "WEEK" else amount
        low, high = _MONTHLY_BOUNDS[market]
        if low <= monthly <= high:
            facts.update(price_minor=amount * 100, currency=currency, price_period=period)
            break
    if "price_minor" not in facts:
        # No period stated, but an explicit "starting at / from" rent: kept as a
        # monthly lower bound only when it is a plausible monthly rent.
        match = re.search(
            rf"{_FROM_WORDS}\s*(?:{symbol})\s?(\d{{1,3}}(?:,\d{{2,3}})+|\d{{2,6}})(?:\.\d{{2}})?",
            snippet,
            re.IGNORECASE,
        )
        if match:
            amount = int(match.group(1).replace(",", ""))
            low, high = _MONTHLY_BOUNDS[market]
            if low <= amount <= high:
                facts.update(price_minor=amount * 100, currency=currency, price_period="MONTH_FROM")
    # Bedrooms win over "studio" when both appear ("studio, 1-2 bedrooms"):
    # the listing then has rooms to live in. Studio-only stays "Studio" and
    # is dropped by _web_hit.
    beds_range = _BEDROOM_RANGE.search(snippet)
    beds = _BEDROOMS.search(snippet)
    if beds_range and 0 < int(beds_range.group(1)) < int(beds_range.group(2)) < 10:
        facts["room_type"] = f"{beds_range.group(1)}-{beds_range.group(2)} bedrooms"
    elif beds and 0 < int(beds.group(1) or beds.group(2)) < 10:
        n = int(beds.group(1) or beds.group(2))
        facts["room_type"] = f"{n} bedroom" + ("s" if n > 1 else "")
    elif _STUDIO.search(snippet):
        facts["room_type"] = "Studio"
    return facts


def _host_matches(host: str, domain: str) -> bool:
    host = host.lower().rstrip(".")
    return host == domain or host.endswith("." + domain)


def _web_hit(url: str, text: str, domains: list[str], market: str) -> WebHit | None:
    """A search result as a WebHit when it is on an approved domain and looks
    like a home to rent; None otherwise. `text` (title + snippet) is only
    scanned here and then discarded."""
    if not url.startswith(("http://", "https://")):
        return None
    parsed = httpx.URL(url)
    domain = next((d for d in domains if parsed.host and _host_matches(parsed.host, d)), None)
    if not domain or _NON_RENTAL_PATH.search(parsed.path) or _NON_RENTAL_TEXT.search(text):
        return None
    facts = extract_listing_facts(text, market)
    if not is_home_to_live_in(facts.get("room_type")):
        return None
    return WebHit(domain=domain, url=url, **facts)


# No internet-search provider is used: none of ZR-SEARCH-003, ZR-PARTNER-001 or ZR-EXT-API-001
# names one (Brave, Parallel and TinyFish were removed). The approved-website plumbing around
# this stays, but with no provider the approved-website search step finds nothing.
WebSearchProvider = Any
WEB_SEARCH_PROVIDERS: dict[str, WebSearchProvider] = {}


def web_search_providers() -> list[WebSearchProvider]:
    return []


def web_search_provider() -> WebSearchProvider | None:
    return None


_web_cache: dict[tuple[str, str, str, tuple[str, ...]], tuple[float, list[WebHit]]] = {}


def fetch_web_hits(
    provider: WebSearchProvider,
    *,
    city: str,
    market: str,
    domains: list[str],
    limit: int,
    ttl_seconds: int,
) -> list[WebHit]:
    """Search approved sites for rentals in a city (or reuse a fresh cached
    result). Errors return no hits rather than failing the search."""
    if not domains:
        return []
    key = (provider.source_id, city.strip().lower(), market, tuple(sorted(domains)))
    now = time.monotonic()
    hit = _web_cache.get(key)
    if hit and hit[0] > now:
        return hit[1][:limit]
    try:
        with httpx.Client(
            timeout=settings.external_listing_timeout_seconds, follow_redirects=False
        ) as client:
            hits = provider.search(client, city=city, market=market, domains=domains, limit=limit)
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("web search failed: %s", type(exc).__name__)
        return []
    if ttl_seconds > 0:
        _web_cache[key] = (now + ttl_seconds, hits)
    return hits[:limit]
