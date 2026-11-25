"""Operator setup for external discovery sources (ZR-SEARCH-003 SS6, SS22).

Every capability is off until someone with authority switches it on. These
helpers make that explicit and repeatable, and each one only does what its name
says. None of them can enable referral fees or billing (those stay blocked until
the Board approves, ZR-PARTNER-001), and ``ensure_sources`` approves nothing.
"""

from __future__ import annotations

import os
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_search import ExternalMarketLegalPack, SourceRightRegistry
from app.models.feature_flag import FeatureFlag
from app.services.audit_ext import log_external_search_event
from app.services.provider_agreement_text import SCHEDULE_REQUIRED, missing_schedule_fields

# Fields a card may show (see search_orchestrator._card_from_candidate).
CARD_FIELDS = ["approx_location", "advertised_price", "room_type"]

# The four flags that make external discovery and outreach live. Referral
# billing is deliberately absent.
ENABLE_FLAGS = ("external.search_fallback", "external.provider_outreach", "external.public_search_fallback")

# Known sources, registered for review and approved for nothing.
KNOWN_SOURCES: dict[str, dict[str, Any]] = {
    "rentcast": dict(name="RentCast", territories=["US"], terms="https://www.rentcast.io/api", ttl=86400,
                     key="rentcast_api_key", attribution=False),
    "domain_au": dict(name="Domain (Australia)", territories=["AU"], terms="https://www.domain.com.au/group/api-terms-and-conditions/",
                      ttl=3600, key="domain_api_key", attribution=True),
    "brave_web": dict(name="Brave Search", territories=["GB", "US"], terms="https://brave.com/search/api/",
                      ttl=3600, key="brave_search_api_key", attribution=True),
    "parallel_web": dict(name="Parallel Search", territories=["GB", "US", "IN"], terms="https://parallel.ai/terms-of-service",
                         ttl=3600, key="parallel_api_key", attribution=False),
    "tinyfish_web": dict(name="TinyFish Search", territories=["GB", "US", "IN"], terms="https://www.tinyfish.ai",
                         ttl=3600, key="tinyfish_api_key", attribution=False),
}


def _audit(db: Session, action: str, resource_id: str, reason: str) -> None:
    log_external_search_event(db, action=action, resource_type="external_setup", resource_id=resource_id, reason=reason)


def ensure_sources(db: Session) -> list[str]:
    """Register every known source in REVIEW, unapproved. Existing rows are left alone."""
    created = []
    for source_id, d in KNOWN_SOURCES.items():
        if db.query(SourceRightRegistry).filter_by(source_id=source_id).first():
            continue
        db.add(SourceRightRegistry(
            source_id=source_id, source_name_internal=d["name"], territories=d["territories"],
            acquisition_mode="LICENSED_API", terms_reference=d["terms"], cache_ttl_seconds=d["ttl"],
            attribution_required=d["attribution"], permitted_fields=[], status="REVIEW",
            legal_approved=False, security_approved=False, display_permitted=False,
        ))
        created.append(source_id)
    db.flush()
    return created


def enable_source(db: Session, source_id: str, *, approved_by: str, display: bool | None = None) -> SourceRightRegistry:
    """Approve one source for use. Domain defaults to internal-only display
    because its terms need attribution and a link to the original listing."""
    row = db.query(SourceRightRegistry).filter_by(source_id=source_id).first()
    if row is None:
        raise ValueError(f"unknown source {source_id!r}; run ensure first")
    show = (source_id != "domain_au") if display is None else display
    row.legal_approved = row.security_approved = True
    row.status = "ACTIVE"
    row.display_permitted = row.masking_permitted = show
    row.permitted_fields = list(CARD_FIELDS) if show else []
    _audit(db, "setup.source_enabled", row.source_id, f"by={approved_by};display={show}")
    db.flush()
    return row


def add_site(db: Session, domain: str, markets: list[str], *, approved_by: str, name: str | None = None) -> SourceRightRegistry:
    """Approve one website that web search results may come from (PUBLIC_FETCH)."""
    domain = domain.strip().lower().removeprefix("https://").removeprefix("http://").strip("/")
    if not domain or "/" in domain or " " in domain or "." not in domain:
        raise ValueError("domain must look like agency.example.co.uk")
    source_id = "site:" + domain
    row = db.query(SourceRightRegistry).filter_by(source_id=source_id).first()
    if row is None:
        row = SourceRightRegistry(source_id=source_id, source_name_internal=name or domain,
                                  acquisition_mode="PUBLIC_FETCH", terms_reference=f"https://{domain}")
        db.add(row)
    row.site_domain = domain
    row.territories = [m.upper() for m in markets]
    row.legal_approved = row.security_approved = True
    row.display_permitted = row.masking_permitted = True
    row.permitted_fields = list(CARD_FIELDS)
    row.status = "ACTIVE"
    _audit(db, "setup.site_approved", source_id, f"by={approved_by};markets={row.territories}")
    db.flush()
    return row


def enable_market(db: Session, market: str, *, approved_by: str) -> ExternalMarketLegalPack:
    """Create the next ACTIVE legal pack for a market with discovery, visitor
    search, website sources, provider outreach and introduction release on.
    Referral fees and sensitive filters are never switched on here."""
    market = market.upper()
    latest = (db.query(ExternalMarketLegalPack).filter_by(market_code=market)
              .order_by(ExternalMarketLegalPack.version.desc()).first())
    for old in db.query(ExternalMarketLegalPack).filter_by(market_code=market, status="ACTIVE"):
        old.status = "SUSPENDED"  # exactly one ACTIVE pack per market
    pack = ExternalMarketLegalPack(
        market_code=market, version=(latest.version + 1) if latest else 1, status="ACTIVE",
        agreement_schedule=(latest.agreement_schedule if latest else None),  # Legal's Schedule A carries forward
        legal_approved=True, privacy_approved=True, commercial_approved=True, approved_by=approved_by,
        external_search_enabled=True, public_visitor_search_enabled=True, public_fetch_enabled=True,
        provider_outreach_enabled=True, permitted_outreach_channels=["EMAIL", "PLATFORM_MESSAGE"],
        direct_contact_release_enabled=True, referral_fees_enabled=False, sensitive_filters_enabled=False,
    )
    db.add(pack)
    _audit(db, "setup.market_enabled", market, f"by={approved_by};version={pack.version}")
    db.flush()
    return pack


def set_schedule(db: Session, market: str, schedule: dict, *, approved_by: str) -> ExternalMarketLegalPack:
    """Load Legal's Schedule A for a market's active pack (ZR-PARTNER-001 section 6).
    Refuses anything incomplete or still holding a bracketed placeholder, so an
    unfinished agreement can never be sent."""
    market = market.upper()
    pack = db.query(ExternalMarketLegalPack).filter_by(market_code=market, status="ACTIVE").first()
    if pack is None:
        raise ValueError(f"no ACTIVE legal pack for {market}; run enable-market first")
    missing = missing_schedule_fields(schedule)
    if missing:
        raise ValueError("Schedule A incomplete or still a placeholder: " + ", ".join(missing))
    pack.agreement_schedule = {k: str(schedule[k]).strip() for k in SCHEDULE_REQUIRED}
    _audit(db, "setup.schedule_loaded", market, f"by={approved_by};pack_version={pack.version}")
    db.flush()
    return pack


# Search and cards only: nothing is ever emailed to a provider while this is all that is on.
SEARCH_ONLY_FLAGS = ("external.search_fallback", "external.public_search_fallback")


def enable_flags(db: Session, *, approved_by: str, search_only: bool = False) -> list[str]:
    names = SEARCH_ONLY_FLAGS if search_only else ENABLE_FLAGS
    for name in names:
        row = db.query(FeatureFlag).filter_by(name=name).first()
        if row is None:
            db.add(FeatureFlag(name=name, value=True, note="enabled by setup", enabled_by=approved_by))
        else:
            row.value, row.enabled_by = True, approved_by
    _audit(db, "setup.flags_enabled", "external", f"by={approved_by};flags={list(names)}")
    db.flush()
    return list(names)


def status(db: Session) -> dict[str, Any]:
    """What is configured right now. Keys are reported as set / not set only."""
    flags = {f.name: f.value for f in db.query(FeatureFlag).filter(FeatureFlag.name.like("external.%"))}
    return {
        "sources": [
            {"source_id": r.source_id, "mode": r.acquisition_mode, "status": r.status,
             "approved": bool(r.legal_approved and r.security_approved), "display": r.display_permitted,
             "territories": r.territories, "site": r.site_domain,
             "key_set": bool(getattr(settings, KNOWN_SOURCES[r.source_id]["key"], "").strip())
             if r.source_id in KNOWN_SOURCES else None}
            for r in db.query(SourceRightRegistry).order_by(SourceRightRegistry.source_id)
        ],
        "markets": [
            {"market": p.market_code, "version": p.version, "status": p.status,
             "search": p.external_search_enabled, "visitor_search": p.public_visitor_search_enabled,
             "outreach": p.provider_outreach_enabled,
             "schedule_a_missing": missing_schedule_fields(p.agreement_schedule)}
            for p in db.query(ExternalMarketLegalPack).order_by(ExternalMarketLegalPack.market_code)
        ],
        "flags": {n: flags.get(n, False) for n in (*ENABLE_FLAGS, "external.referral_billing")},
        "esign": {"provider": settings.esign_provider or None, "webhook_secret_set": bool(settings.esign_webhook_secret)},
        "web_search_provider": settings.web_search_provider or None,
    }


def check_source(source_id: str, city: str = "Denver") -> dict[str, Any]:
    """Make ONE live request to a source and say what happened, in plain words.
    Never returns or prints the key. Uses one of the provider's requests."""
    import httpx

    from app.services.external_providers import PROVIDERS

    provider = PROVIDERS.get(source_id)
    if provider is None:
        raise ValueError(f"no live adapter for {source_id!r} (live adapters: {', '.join(sorted(PROVIDERS))})")
    if not provider.configured():
        return {"source": source_id, "ok": False, "reason": "no API key is set in backend/.env"}
    try:
        with httpx.Client(timeout=settings.external_listing_timeout_seconds, follow_redirects=False) as client:
            rows = provider.search(client, city=city, limit=1)
    except httpx.HTTPStatusError as exc:
        return {"source": source_id, "ok": False, "http_status": exc.response.status_code,
                "reason": " ".join(exc.response.text[:200].split())}
    except httpx.HTTPError as exc:
        return {"source": source_id, "ok": False, "reason": f"network error: {type(exc).__name__}"}
    return {"source": source_id, "ok": True, "city": city, "listings_returned": len(rows)}


def operator_label() -> str:
    return "setup_script:" + (os.environ.get("USERNAME") or os.environ.get("USER") or "unknown")
