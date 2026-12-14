"""The state a visitor means when they search a US city (RentCast API ``state`` parameter).

A city name is not unique: Birmingham exists in Michigan and Alabama, Palmer in Massachusetts and Alaska. The source
takes a ``state`` and the website search only had a city, so the wrong place could come back. A visitor can type
"Palmer, MA" (or "Palmer, Massachusetts"); the website route splits it, so the internal search still matches on the
plain city and only the external source gets the state. The hint travels in a context variable so the shared
orchestrator is not touched.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

_STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO",
    "connecticut": "CT", "delaware": "DE", "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY", "north carolina": "NC",
    "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA",
    "rhode island": "RI", "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX",
    "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA", "west virginia": "WV",
    "wisconsin": "WI", "wyoming": "WY", "district of columbia": "DC",
}
_CODES = set(_STATES.values())
_SPLIT = re.compile(r"^(?P<city>.+?)\s*,\s*(?P<state>[A-Za-z .]+?)\s*\.?$")

search_region: ContextVar[str | None] = ContextVar("external_search_region", default=None)


def state_code(text: str | None) -> str | None:
    """A US state as a two-letter code from a code or a full name, else None."""
    value = " ".join((text or "").replace(".", "").split())
    if not value:
        return None
    if value.upper() in _CODES:
        return value.upper()
    return _STATES.get(value.lower())


def split_city_region(city: str, region: str | None = None) -> tuple[str, str | None]:
    """("Palmer", "MA") from "Palmer, MA" or from a city plus a ``region``. An unrecognised suffix is left in the
    city (a visitor may type a county or a country), and an explicit ``region`` wins."""
    text = " ".join((city or "").split())
    code = state_code(region)
    match = _SPLIT.match(text)
    if match:
        found = state_code(match.group("state"))
        if found:
            return match.group("city").strip(), code or found
    return text, code


@contextmanager
def region_hint(region: str | None) -> Iterator[None]:
    token = search_region.set(region)
    try:
        yield
    finally:
        search_region.reset(token)
