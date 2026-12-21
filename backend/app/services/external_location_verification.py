"""Location-based verification of an external room (ZR-EXT-DQ-001 SS4.1, SS7.1; ZR-EXT-GATE-003 G03, C18, C19).

A geocode is a claim, not proof that a room exists. So:

* ``verify_geocode`` asks an address provider about the candidate's address and records what it found as evidence,
  EXACT and FUZZY kept apart. It can end PASS, FAIL, CONFLICT or INCONCLUSIVE; a provider that is unreachable is
  INCONCLUSIVE, never a pass.
* ``record_provider_evidence`` records the second, independent kind of proof SS7.1 asks for: a documented listing
  authority that links the room to the property, an authenticated viewing, a geotagged capture, or the provider's
  own room link. Only a reference hash is kept.
* ``location_state`` combines them. CORROBORATED needs an EXACT geocode pass AND at least one provider-linked
  proof; a geocode alone is only GEOCODED_ONLY (``LOCATION_UNCONFIRMED``). A failing or conflicting item wins.
* The verified private point stays encrypted and is never returned; the public only ever gets the approximate
  location (SS7.1: private and public location are preserved independently).

Nothing here is automatic on the search path: a geocode costs map quota, so it runs on an explicit request.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_location import ExternalLocationEvidence
from app.models.external_search import ExternalOpportunity
from app.services.audit_ext import log_external_search_event
from app.services.external_location_quality import assess_location
from app.services.external_search_crypto import decrypt_contact, encrypt_optional

GEOCODE_EXACT, GEOCODE_FUZZY = "GEOCODE_EXACT", "GEOCODE_FUZZY"
PROVIDER_KINDS = ("LISTING_AUTHORITY_DOCUMENT", "AUTHENTICATED_VIEWING", "GEOTAGGED_CAPTURE", "PROVIDER_ROOM_LINK")
PASS, FAIL, CONFLICT, INCONCLUSIVE = "PASS", "FAIL", "CONFLICT", "INCONCLUSIVE"

# Location states (worst first). Only CORROBORATED counts as a corroborated property.
UNREVIEWED, UNRESOLVED, GEOCODED_ONLY, CORROBORATED, FAILED, DISPUTED = (
    "UNREVIEWED", "UNRESOLVED", "GEOCODED_ONLY", "CORROBORATED", "FAILED", "DISPUTED")

EXACT_PRECISIONS = ("ROOFTOP", "PARCEL", "INTERPOLATED")
FUZZY_PRECISIONS = ("STREET",)
# A "centroid" is the middle of a locality or postcode, not a place: APPROXIMATE precision.
OUTLIER_METERS_DEFAULT = 500


@dataclass
class GeocodeOutcome:
    result: str
    match: str  # EXACT | FUZZY | NONE
    precision: str | None = None
    reasons: list[str] = field(default_factory=list)
    latitude: float | None = None
    longitude: float | None = None
    provider: str = ""


Geocoder = Callable[[str, str], Any]  # (address, country_code) -> app.services.location.ValidationResult


# "Unit 9", "Apt 4B", "Suite 200", "Flat 3", "#12": the part of a one-line address that names a unit inside the building.
_UNIT_PART = re.compile(r",?\s*((?:\b(?:unit|apt\.?|apartment|suite|ste\.?|flat|room)\s+[\w-]+)|#\s?[\w-]+)", re.IGNORECASE)


def split_unit(address: str) -> tuple[str, str]:
    """("3129 High St, Unit 9, Palmer, MA", ...) -> ("3129 High St, Palmer, MA", "Unit 9").
    Geocoders place a building, not a unit. A unit left inside the street line makes them answer "partial match", which
    this check used to report as "more than one possible match". Returns (address without the unit, the unit or "")."""
    match = _UNIT_PART.search(address)
    if not match:
        return address, ""
    rest = (address[: match.start()] + address[match.end():]).strip(" ,")
    return re.sub(r"\s*,\s*,", ",", rest), match.group(1).strip()


def _default_geocoder(address: str, country_code: str) -> Any:
    from app.services import location as loc

    street, unit = split_unit(address)
    return loc.validate(loc.CanonicalAddress(address_line_1=street, address_line_2=unit, country_code=country_code))


def _country_of(opp: ExternalOpportunity) -> str:
    from app.services.location import country_for_jurisdiction

    return country_for_jurisdiction(opp.market_code) or str(opp.market_code or "")


def _source_point(opp: ExternalOpportunity) -> tuple[float, float] | None:
    facts = opp.raw_data if isinstance(opp.raw_data, dict) else {}
    lat, lon = facts.get("source_latitude"), facts.get("source_longitude")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and not isinstance(lat, bool):
        return float(lat), float(lon)
    return None


def evaluate_geocode(
    address: str | None, *, country_code: str, source_point: tuple[float, float] | None, geocoder: Geocoder,
    outlier_meters: int = OUTLIER_METERS_DEFAULT,
) -> GeocodeOutcome:
    """Judge one address. Pure apart from the injected ``geocoder``."""
    from app.services import location as loc

    quality = assess_location(address, *(source_point or (None, None)))
    if quality.state in ("NO_ADDRESS", "COORDINATES_INVALID"):
        return GeocodeOutcome(FAIL, "NONE", reasons=list(quality.reasons))
    if quality.state == "AREA_ONLY":
        return GeocodeOutcome(INCONCLUSIVE, "NONE", reasons=["LOCATION_AREA_ONLY"])
    if quality.state == "UNIT_AMBIGUOUS":
        # C19: a multi-unit building with no unit named cannot place a room.
        return GeocodeOutcome(INCONCLUSIVE, "NONE", reasons=["LOCATION_UNIT_AMBIGUOUS"])
    try:
        found = geocoder(str(address), country_code)
    except loc.LocationUnavailable:
        return GeocodeOutcome(INCONCLUSIVE, "NONE", reasons=["GEOCODER_UNAVAILABLE"])
    except Exception:  # noqa: BLE001 - an address provider failure is never a pass
        return GeocodeOutcome(INCONCLUSIVE, "NONE", reasons=["GEOCODER_ERROR"])
    place = getattr(found, "location", None)
    provider = getattr(found, "provider", "") or ""
    if place is None or getattr(found, "status", "") == "UNRESOLVED":
        return GeocodeOutcome(FAIL, "NONE", reasons=["GEOCODE_NOT_FOUND"], provider=provider)
    out = GeocodeOutcome(PASS, "NONE", precision=place.precision, latitude=place.latitude, longitude=place.longitude, provider=provider)
    found_country = str(getattr(getattr(found, "canonical", None), "country_code", "") or "")
    if country_code and found_country and found_country != country_code:
        out.result, out.reasons = FAIL, ["COUNTRY_MISMATCH"]
        return out
    if place.house_number_matched is False:
        out.result, out.reasons = FAIL, ["HOUSE_NUMBER_MISMATCH"]
        return out
    if getattr(place, "geocode_status", "RESOLVED") == "AMBIGUOUS" or getattr(found, "status", "") == "PARTIAL":
        out.result, out.reasons = INCONCLUSIVE, ["GEOCODE_AMBIGUOUS"]
        return out
    if place.precision in EXACT_PRECISIONS:
        out.match = "EXACT"
    elif place.precision in FUZZY_PRECISIONS:
        out.match, out.result, out.reasons = "FUZZY", INCONCLUSIVE, ["STREET_LEVEL_ONLY"]
    else:
        out.match, out.result, out.reasons = "FUZZY", INCONCLUSIVE, ["POSTAL_CENTROID"]  # a locality middle, not a place
    if out.match == "EXACT" and source_point is not None:
        if loc.distance_meters(source_point[0], source_point[1], place.latitude, place.longitude) > outlier_meters:
            out.result, out.reasons = CONFLICT, ["COORDINATE_MISMATCH"]  # C18: the source's point and the geocode disagree
    return out


def _add(db: Session, opp: ExternalOpportunity, *, kind: str, result: str, actor: str, precision: str | None = None,
         reasons: list[str] | None = None, point: tuple[float, float] | None = None, evidence_hash: str | None = None,
         provider: str | None = None) -> ExternalLocationEvidence:
    row = ExternalLocationEvidence(
        opportunity_id=opp.id, kind=kind, result=result, precision=precision, reasons=list(reasons or []),
        private_location_encrypted=encrypt_optional(f"{point[0]},{point[1]}") if point else None,
        evidence_hash=evidence_hash, provider=provider, recorded_by=actor[:120], recorded_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()
    log_external_search_event(db, action="external_location.evidence", resource_type="external_opportunity",
                              resource_id=str(opp.id), reason=f"{kind};{result};{','.join(reasons or [])}"[:480])
    return row


def verify_geocode(db: Session, opp: ExternalOpportunity, *, actor: str, geocoder: Geocoder | None = None) -> ExternalLocationEvidence:
    """Geocode the candidate's address and record the result as EXACT or FUZZY evidence."""
    address = decrypt_contact(opp.exact_address_encrypted) if opp.exact_address_encrypted else None
    outcome = evaluate_geocode(
        address, country_code=_country_of(opp), source_point=_source_point(opp), geocoder=geocoder or _default_geocoder,
        outlier_meters=int(getattr(settings, "external_location_outlier_meters", OUTLIER_METERS_DEFAULT)),
    )
    point = (outcome.latitude, outcome.longitude) if outcome.latitude is not None and outcome.longitude is not None else None
    return _add(db, opp, kind=GEOCODE_EXACT if outcome.match == "EXACT" else GEOCODE_FUZZY, result=outcome.result, actor=actor,
                precision=outcome.precision, reasons=outcome.reasons, point=point, provider=outcome.provider or None)


def record_provider_evidence(db: Session, opp: ExternalOpportunity, *, kind: str, artifact_ref: str, actor: str) -> ExternalLocationEvidence:
    """A provider-linked proof that ties the room to the property. Only a hash of the reference is stored."""
    if kind not in PROVIDER_KINDS:
        raise ValueError(f"unknown evidence kind {kind!r}")
    if not artifact_ref or not artifact_ref.strip():
        raise ValueError("an artifact reference is required")
    digest = hashlib.sha256(artifact_ref.strip().encode()).hexdigest()
    return _add(db, opp, kind=kind, result=PASS, actor=actor, evidence_hash=digest)


def _rows(db: Session, opp: ExternalOpportunity) -> list[ExternalLocationEvidence]:
    return (db.query(ExternalLocationEvidence).filter_by(opportunity_id=opp.id)
            .order_by(ExternalLocationEvidence.id).all())


def state_from_rows(rows: list[Any]) -> tuple[str, list[str]]:
    """(state, reason codes) from the evidence. The newest row of each kind counts."""
    latest: dict[str, Any] = {}
    for r in rows:
        latest[r.kind] = r
    if not latest:
        return UNREVIEWED, ["LOCATION_NOT_REVIEWED"]
    geo = latest.get(GEOCODE_EXACT) or latest.get(GEOCODE_FUZZY)
    # A later geocode of any grade replaces an earlier one of the other grade.
    exact, fuzzy = latest.get(GEOCODE_EXACT), latest.get(GEOCODE_FUZZY)
    if exact is not None and fuzzy is not None:
        geo = exact if exact.id > fuzzy.id else fuzzy
    reasons: list[str] = []
    if geo is not None:
        reasons += list(geo.reasons or [])
        if geo.result == CONFLICT:
            return DISPUTED, reasons
        if geo.result == FAIL:
            return FAILED, reasons
    provider = [latest[k] for k in PROVIDER_KINDS if k in latest and latest[k].result == PASS]
    exact_pass = geo is not None and geo.kind == GEOCODE_EXACT and geo.result == PASS
    if exact_pass and provider:
        return CORROBORATED, []
    if exact_pass:
        return GEOCODED_ONLY, ["LOCATION_UNCONFIRMED", "NO_PROVIDER_LINKED_EVIDENCE"]  # a geocode is not proof (SS7.1)
    if geo is not None:
        return UNRESOLVED, reasons or ["LOCATION_UNRESOLVED"]
    return UNRESOLVED, ["LOCATION_UNCONFIRMED", "NO_GEOCODE"]


def location_state(db: Session, opp: ExternalOpportunity) -> tuple[str, list[str]]:
    return state_from_rows(_rows(db, opp))


def describe_location(db: Session, opp: ExternalOpportunity) -> dict[str, Any]:
    """What may leave the server about a candidate's location: its state, reasons and the public precision.
    The verified private point and the exact address are never included."""
    state, reasons = location_state(db, opp)
    return {
        "state": state, "reasons": reasons, "publicPrecision": "APPROXIMATE",
        "privateLocationHeld": any(r.private_location_encrypted for r in _rows(db, opp)),
        "evidence": [{"kind": r.kind, "result": r.result, "precision": r.precision, "recordedAt": r.recorded_at.isoformat()}
                     for r in _rows(db, opp)],
    }


def cross_listing_conflicts(db: Session, opp: ExternalOpportunity, *, outlier_meters: int | None = None) -> list[int]:
    """Other candidates with the same canonical building key whose verified points are far apart. The same building
    cannot be in two places; the rooms are not merged, the conflict is reported (SS7.1)."""
    from app.services.location import distance_meters

    if not opp.canonical_key:
        return []
    limit = outlier_meters or int(getattr(settings, "external_location_outlier_meters", OUTLIER_METERS_DEFAULT))

    def point(o: ExternalOpportunity) -> tuple[float, float] | None:
        for r in reversed(_rows(db, o)):
            if r.private_location_encrypted:
                try:
                    lat, lon = decrypt_contact(r.private_location_encrypted).split(",")
                    return float(lat), float(lon)
                except ValueError:
                    return None
        return None

    mine = point(opp)
    if mine is None:
        return []
    out = []
    for other in db.query(ExternalOpportunity).filter(ExternalOpportunity.canonical_key == opp.canonical_key,
                                                      ExternalOpportunity.id != opp.id):
        theirs = point(other)
        if theirs is not None and distance_meters(mine[0], mine[1], theirs[0], theirs[1]) > limit:
            out.append(other.id)
    return out


def summary(db: Session) -> dict[str, int]:
    """Counts by location state across candidates that have any evidence, for the G03 sample (SS6.2)."""
    counts: dict[str, int] = {}
    ids = {r.opportunity_id for r in db.query(ExternalLocationEvidence.opportunity_id).distinct()}
    for opp_id in ids:
        opp = db.get(ExternalOpportunity, opp_id)
        if opp is not None:
            state, _ = location_state(db, opp)
            counts[state] = counts.get(state, 0) + 1
    return counts
