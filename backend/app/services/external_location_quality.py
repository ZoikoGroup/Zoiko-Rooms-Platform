"""How far an external candidate's address can be trusted as a place (ZR-EXT-DQ-001 SS7.1, T13).

A source address, or coordinates, are claims, not proof that a building or a room exists. This module only
says what the address text itself can and cannot support, so nothing downstream claims an exact location it
has no basis for. Pure functions; the address and coordinates never leave the caller.

States (worst to best):
* ``NO_ADDRESS``: nothing to locate.
* ``COORDINATES_INVALID``: out of range or the null island (0, 0).
* ``AREA_ONLY``: no street number; the place is an area, not a building.
* ``UNIT_AMBIGUOUS``: a street address that looks like a multi-unit building but names no unit.
* ``UNCORROBORATED``: a complete-looking address that no independent source has confirmed.

There is deliberately no "verified" state: corroboration needs an independent geocoder or property evidence,
which this module does not do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_HAS_NUMBER = re.compile(r"^\s*\d+[a-z]?\b|^\s*(?:flat|apt|apartment|unit|suite|#)\s*\w+", re.IGNORECASE)
# A unit marker followed by an identifier that holds a digit or is a single letter ("Unit 4B", "Apt C", "#12").
_UNIT = re.compile(
    r"(?:\b(?:apt|apartment|unit|suite|ste|flat|room|rm)\b\.?\s*#?\s*|#\s*)(?:[\w-]*\d[\w-]*|[a-z]\b)",
    re.IGNORECASE,
)
# Words that mark a building holding many separate dwellings.
_MULTI_UNIT = re.compile(r"\b(?:apartments?|condos?|condominiums?|tower|court|plaza|lofts?|residences|manor|house)\b", re.IGNORECASE)


@dataclass(frozen=True)
class LocationAssessment:
    state: str
    reasons: list[str] = field(default_factory=list)


def assess_location(address: str | None, latitude: float | None = None, longitude: float | None = None) -> LocationAssessment:
    if latitude is not None or longitude is not None:
        try:
            lat, lon = float(latitude), float(longitude)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return LocationAssessment("COORDINATES_INVALID", ["COORDINATES_INVALID"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            return LocationAssessment("COORDINATES_INVALID", ["COORDINATES_INVALID"])
    text = " ".join((address or "").split())
    if not text:
        return LocationAssessment("NO_ADDRESS", ["NO_ADDRESS"])
    if not _HAS_NUMBER.search(text):
        return LocationAssessment("AREA_ONLY", ["LOCATION_AREA_ONLY"])
    if _MULTI_UNIT.search(text) and not _UNIT.search(text):
        return LocationAssessment("UNIT_AMBIGUOUS", ["LOCATION_UNIT_AMBIGUOUS"])
    return LocationAssessment("UNCORROBORATED", ["LOCATION_NOT_CORROBORATED"])
