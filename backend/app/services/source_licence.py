"""Source licence and entitlement rules (ZR-EXT-API-001 SS3, SS7.1, SS11, SS14).

Public visibility is not an API licence, and neither is an API key or an HTTP 200.
``evaluate_use`` says, for one source and one purpose, whether every required right is
present. It fails closed: an expired licence, a kill switch, an upload-only interface
mistaken for a read API, a source needing a written exception that has none, or an
explicit "not allowed" each block, with a code that says why.

``CATALOG`` is the source list from the engineering response. It records what each
source is and what it needs. It does NOT contain endpoints or field mappings for
sources that have no tested adapter: the spec says to map those from real sample
records, and never to invent an endpoint.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

READ_SEARCH = "READ_SEARCH"
PARTNER_FEED = "PARTNER_FEED"
UPLOAD_ONLY = "UPLOAD_ONLY"  # publishes OUR stock to them; cannot retrieve theirs (SR-19)

QUERY, DISPLAY, CACHE, CONTACT_OUTREACH = "QUERY", "DISPLAY", "CACHE", "CONTACT_OUTREACH"
PURPOSES = (QUERY, DISPLAY, CACHE, CONTACT_OUTREACH)


@dataclass(frozen=True)
class CatalogEntry:
    source_id: str
    name: str
    markets: tuple[str, ...]
    kind: str
    wave: str  # P0..P3 from the procurement plan
    needs_contract: bool  # a written agreement or exception is required before production
    note: str


CATALOG: dict[str, CatalogEntry] = {e.source_id: e for e in (
    CatalogEntry("rentcast", "RentCast", ("US",), READ_SEARCH, "P0", False,
                 "Rental PROPERTY records, not rooms; whole units until a room assertion exists."),
    CatalogEntry("mls_grid", "MLS Grid (RESO)", ("US",), READ_SEARCH, "P1", True,
                 "Per-MLS licence; a listing in the feed does not authorise referral solicitation."),
    CatalogEntry("street_co_uk", "Street.co.uk agency feed", ("GB",), PARTNER_FEED, "P1", True,
                 "Agency-issued access token; confirm the agency authorises publication and lead introduction."),
    CatalogEntry("reapit", "Reapit agency feed", ("GB",), PARTNER_FEED, "P1", True,
                 "Entitlements, endpoints and fields confirmed per agency."),
    CatalogEntry("idealista", "idealista Search API", ("ES", "IT", "PT"), READ_SEARCH, "P2", True,
                 "Access request required; verify territory, room taxonomy, caching and contact rights in writing."),
    CatalogEntry("crea_ddf", "CREA DDF", ("CA",), READ_SEARCH, "P2", True,
                 "Broker-approved distribution; a listing is not an individual room."),
    CatalogEntry("domain_au", "Domain Agents & Listings", ("AU",), READ_SEARCH, "P2", False,
                 "API package is issued on Domain's approval, so a key already implies one; still confirm "
                 "marketplace use in writing. Attribution and link-out required, so cards stay internal-only."),
    CatalogEntry("rea_au", "REA Listing Export", ("AU",), PARTNER_FEED, "P2", True,
                 "Authorised customers' own inventory only; not a public read feed."),
    CatalogEntry("trademe_nz", "Trade Me Flatmates / Rental Search", ("NZ",), READ_SEARCH, "P2", True,
                 "Standard terms restrict marketing, combining and resale: written permission BEFORE production."),
    CatalogEntry("rightmove", "Rightmove", ("GB",), UPLOAD_ONLY, "-", True,
                 "No read API. The feed is an upload route; never register it as a search source."),
    CatalogEntry("housinganywhere", "HousingAnywhere", ("EU",), UPLOAD_ONLY, "-", True,
                 "Partner API publishes and syncs the partner's OWN supply; not a bulk read or lead feed."),
)}


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _get(rule: Any, key: str) -> Any:
    return rule.get(key) if isinstance(rule, dict) else getattr(rule, key, None)


def evaluate_use(
    rule: Any, *, purpose: str, market: str | None = None, now: datetime | None = None
) -> list[str]:
    """Every reason this source may not be used for ``purpose`` (empty list = allowed).
    ``rule`` is the registry rule dict or a SourceRightRegistry row."""
    if purpose not in PURPOSES:
        raise ValueError(f"unknown purpose {purpose!r}")
    now = now or datetime.now(timezone.utc)
    if not rule:
        return ["SOURCE_NOT_ACTIVE"]
    blockers: list[str] = []
    source_id = str(_get(rule, "source_id") or "")
    entry = CATALOG.get(source_id)

    if _get(rule, "kill_switch"):
        blockers.append("KILL_SWITCH")
    if _get(rule, "is_active") is False or (_get(rule, "status") not in (None, "ACTIVE") and not isinstance(rule, dict)):
        blockers.append("SOURCE_NOT_ACTIVE")
    kind = _get(rule, "adapter_kind") or (entry.kind if entry else None)
    if kind == UPLOAD_ONLY:
        blockers.append("UNSUPPORTED_ADAPTER_KIND")  # SR-19
    needs_contract = bool(entry and entry.needs_contract)
    if needs_contract and not (_get(rule, "contract_ref") or _get(rule, "licence_id")):
        blockers.append("CONTRACT_REQUIRED")  # SR-20
    expires, starts = _aware(_get(rule, "licence_expires_at")), _aware(_get(rule, "licence_effective_from"))
    if expires is not None and expires <= now:
        blockers.append("LICENCE_EXPIRED")  # SR-06
    if starts is not None and starts > now:
        blockers.append("LICENCE_NOT_EFFECTIVE")
    if _get(rule, "allow_query") is False:
        blockers.append("QUERY_NOT_ALLOWED")

    if market:
        limit = [str(m).upper() for m in (_get(rule, "geography_limit") or [])]
        if limit and market.upper() not in limit:
            blockers.append("OUTSIDE_GEOGRAPHY")

    if purpose == CACHE and _get(rule, "allow_cache") is False:
        blockers.append("CACHE_NOT_ALLOWED")
    if purpose == DISPLAY and _get(rule, "backlink_requirement"):
        # Masked cards hide the origin; a source that must be linked back to cannot be shown that way (SR-21).
        blockers.append("BACKLINK_INCOMPATIBLE")
    if purpose == CONTACT_OUTREACH:
        direct = _get(rule, "allow_direct_contact")
        if direct is False or (direct is None and not _get(rule, "outreach_permitted")):
            blockers.append("OUTREACH_NOT_ALLOWED")  # SR-07: read/display rights are not contact rights
    return blockers


def golive_gaps(row: Any) -> list[str]:
    """Evidence still missing before a source may be switched LIVE ("No market can
    switch LIVE without evidence for every relevant control", SS14). Empty = ready."""
    gaps: list[str] = []
    entry = CATALOG.get(str(_get(row, "source_id") or ""))
    checks = (
        (_get(row, "licence_id"), "licence_id"),
        (_get(row, "licence_effective_from"), "licence_effective_from"),
        (_get(row, "legal_approved_at"), "legal_approved_at"),
        (_get(row, "security_approved_at"), "security_approved_at"),
        (_get(row, "allow_query") is not None, "allow_query"),
        (_get(row, "allow_cache") is not None, "allow_cache"),
        (_get(row, "includes_room_unit_records") is not None, "includes_room_unit_records"),
        (_get(row, "max_acceptable_age_seconds"), "max_acceptable_age_seconds"),
        (_get(row, "live_verified_at"), "live_verified_at (a real, non-fixture response)"),
    )
    gaps += [name for ok, name in checks if not ok]
    if _get(row, "allow_cache") and not _get(row, "retention_days"):
        gaps.append("retention_days")
    if entry and entry.needs_contract and not _get(row, "contract_ref"):
        gaps.append("contract_ref")
    if entry and entry.kind == UPLOAD_ONLY:
        gaps.append("adapter_kind (upload-only interface cannot be a search source)")
    return gaps
