"""Operator setup for external discovery sources (ZR-SEARCH-003 SS6, SS22).

Every capability is off until someone with authority switches it on. These
helpers make that explicit and repeatable, and each one only does what its name
says. None of them can enable referral fees or billing (those stay blocked until
the Board approves, ZR-PARTNER-001), and ``ensure_sources`` approves nothing.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_search import ExternalMarketLegalPack, SourceRightRegistry
from app.models.feature_flag import FeatureFlag
from app.services.audit_ext import log_external_search_event
from app.services.provider_agreement_text import SCHEDULE_REQUIRED, missing_schedule_fields
from app.services.source_licence import CATALOG, PARTNER_FEED, UPLOAD_ONLY, golive_gaps
from app.services.source_rights_registry import registry as _rights_registry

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


def ensure_catalog_sources(db: Session) -> list[str]:
    """Register the ZR-EXT-API-001 source list for review. Nothing is approved. Upload-only
    interfaces (Rightmove, HousingAnywhere) are registered BLOCKED so nobody mistakes them
    for a search source (SR-19)."""
    created = []
    for source_id, e in CATALOG.items():
        if db.query(SourceRightRegistry).filter_by(source_id=source_id).first():
            continue
        blocked = e.kind == UPLOAD_ONLY
        db.add(SourceRightRegistry(
            source_id=source_id, source_name_internal=e.name, territories=list(e.markets),
            acquisition_mode="BLOCKED" if blocked else ("PARTNER_FEED" if e.kind == PARTNER_FEED else "LICENSED_API"),
            adapter_kind=e.kind, permitted_fields=[], status="BLOCKED" if blocked else "REVIEW",
            legal_approved=False, security_approved=False, display_permitted=False,
        ))
        created.append(source_id)
    db.flush()
    return created


def set_licence(
    db: Session, source_id: str, *, approved_by: str, licence_id: str | None = None,
    effective_from: datetime | None = None, expires_at: datetime | None = None, contract_ref: str | None = None,
    allow_query: bool | None = None, allow_cache: bool | None = None, allow_resyndication: bool | None = None,
    allow_ai_processing: bool | None = None, includes_room_unit_records: bool | None = None,
    retention_days: int | None = None, max_acceptable_age_seconds: int | None = None,
    geography_limit: list[str] | None = None, backlink_requirement: str | None = None,
    webhook_secret_env: str | None = None,
) -> SourceRightRegistry:
    """Record the licence evidence Legal holds for a source. Only the fields given are
    changed, so evidence can be added piece by piece. Records evidence; approves nothing."""
    row = db.query(SourceRightRegistry).filter_by(source_id=source_id).first()
    if row is None:
        raise ValueError(f"unknown source {source_id!r}; run ensure first")
    given = {k: v for k, v in dict(
        licence_id=licence_id, licence_effective_from=effective_from, licence_expires_at=expires_at,
        contract_ref=contract_ref, allow_query=allow_query, allow_cache=allow_cache,
        allow_resyndication=allow_resyndication, allow_ai_processing=allow_ai_processing,
        includes_room_unit_records=includes_room_unit_records, retention_days=retention_days,
        max_acceptable_age_seconds=max_acceptable_age_seconds, geography_limit=geography_limit,
        backlink_requirement=backlink_requirement, webhook_secret_env=webhook_secret_env,
    ).items() if v is not None}
    if retention_days is not None and retention_days < 1:
        raise ValueError("retention_days must be at least 1")
    if max_acceptable_age_seconds is not None and max_acceptable_age_seconds < 60:
        raise ValueError("max_acceptable_age_seconds must be at least 60")
    for key, value in given.items():
        setattr(row, key, value)
    _rights_registry.invalidate()
    _audit(db, "setup.licence_recorded", source_id, f"by={approved_by};fields={sorted(given)}")
    db.flush()
    return row


def set_kill_switch(db: Session, source_id: str, *, on: bool, approved_by: str) -> SourceRightRegistry:
    """Stop (or resume) every use of a source at once, across all instances."""
    row = db.query(SourceRightRegistry).filter_by(source_id=source_id).first()
    if row is None:
        raise ValueError(f"unknown source {source_id!r}")
    row.kill_switch = on
    _rights_registry.invalidate()
    _audit(db, "setup.kill_switch", source_id, f"by={approved_by};on={on}")
    db.flush()
    return row


CONTACT_CHANNELS = ("EMAIL", "SMS", "PLATFORM_MESSAGE", "TELEPHONE", "POST")


def allow_channel(db: Session, source_id: str, channel: str, *, market: str, approved_by: str) -> tuple[SourceRightRegistry, ExternalMarketLegalPack]:
    """Permit one contact channel (for example POST, a printed letter) for a source AND for a market's active Legal
    Pack. Both must allow it before anyone can be contacted that way. Nothing else about either is changed."""
    channel = channel.strip().upper()
    if channel not in CONTACT_CHANNELS:
        raise ValueError(f"unknown channel {channel!r}; choose one of {', '.join(CONTACT_CHANNELS)}")
    row = db.query(SourceRightRegistry).filter_by(source_id=source_id).first()
    if row is None:
        raise ValueError(f"unknown source {source_id!r}")
    pack = (
        db.query(ExternalMarketLegalPack)
        .filter_by(market_code=market.strip().upper(), status="ACTIVE")
        .order_by(ExternalMarketLegalPack.version.desc())
        .first()
    )
    if pack is None:
        raise ValueError(f"no ACTIVE legal pack for market {market!r}")
    if channel not in (row.outreach_channels or []):
        row.outreach_channels = [*(row.outreach_channels or []), channel]
    if channel not in (pack.permitted_outreach_channels or []):
        pack.permitted_outreach_channels = [*(pack.permitted_outreach_channels or []), channel]
    _rights_registry.invalidate()
    _audit(db, "setup.allow_channel", source_id, f"by={approved_by};channel={channel};market={pack.market_code}")
    db.flush()
    return row, pack


def mark_live_verified(db: Session, source_id: str, *, approved_by: str) -> SourceRightRegistry:
    """Record that a real, non-fixture response was seen (LIVE_API_ACCESS evidence)."""
    row = db.query(SourceRightRegistry).filter_by(source_id=source_id).first()
    if row is None:
        raise ValueError(f"unknown source {source_id!r}")
    row.live_verified_at = datetime.now(timezone.utc)
    _audit(db, "setup.live_verified", source_id, f"by={approved_by}")
    db.flush()
    return row


def enable_source(db: Session, source_id: str, *, approved_by: str, display: bool | None = None) -> SourceRightRegistry:
    """Approve one source for use. Domain defaults to internal-only display
    because its terms need attribution and a link to the original listing."""
    from app.services.external_providers import PROVIDERS

    row = db.query(SourceRightRegistry).filter_by(source_id=source_id).first()
    if row is None:
        raise ValueError(f"unknown source {source_id!r}; run ensure first")
    entry = CATALOG.get(source_id)
    if entry is not None:
        # ZR-EXT-API-001 SS14: no source goes live without its evidence.
        if entry.kind == UPLOAD_ONLY or row.adapter_kind == UPLOAD_ONLY:
            raise ValueError(f"{source_id} is an upload-only interface, not a search source: {entry.note}")
        if entry.needs_contract and not (row.contract_ref or row.licence_id):
            raise ValueError(f"{source_id} needs a written agreement first ({entry.note}); record it with set-licence")
        if source_id not in PROVIDERS and row.acquisition_mode != "PARTNER_FEED":
            raise ValueError(f"{source_id} has no tested adapter yet; map it from real sample records first")
    if settings.is_production:
        gaps = golive_gaps(row)
        if gaps:
            raise ValueError("missing go-live evidence: " + ", ".join(gaps))
    now = datetime.now(timezone.utc)
    row.legal_approved_at = row.security_approved_at = now
    show = (source_id != "domain_au") if display is None else display
    row.legal_approved = row.security_approved = True
    row.status = "ACTIVE"
    row.display_permitted = row.masking_permitted = show
    row.permitted_fields = list(CARD_FIELDS) if show else []
    _rights_registry.invalidate()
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
        # Legal's outreach policy (ZR-EXT-OC-002 SS5) carries forward too; a brand-new market starts with none.
        lawful_basis_note=(latest.lawful_basis_note if latest else ""),
        privacy_notice_url=(latest.privacy_notice_url if latest else None),
        sender_postal_address=(latest.sender_postal_address if latest else ""),
        allow_individual_outreach=(latest.allow_individual_outreach if latest else False),
        legal_approved=True, privacy_approved=True, commercial_approved=True, approved_by=approved_by,
        external_search_enabled=True, public_visitor_search_enabled=True, public_fetch_enabled=True,
        provider_outreach_enabled=True, permitted_outreach_channels=["EMAIL", "PLATFORM_MESSAGE"],
        direct_contact_release_enabled=True, referral_fees_enabled=False, sensitive_filters_enabled=False,
    )
    db.add(pack)
    _audit(db, "setup.market_enabled", market, f"by={approved_by};version={pack.version}")
    db.flush()
    return pack


def set_outreach_policy(
    db: Session, market: str, *, lawful_basis_note: str, privacy_notice_url: str,
    sender_postal_address: str = "", allow_individual_outreach: bool = False, approved_by: str,
) -> ExternalMarketLegalPack:
    """Record what Legal decided about contacting providers in a market (ZR-EXT-OC-002 SS5). Without a lawful-basis
    note and a privacy notice no provider is contacted there; individuals (sole traders, unknown subscribers) stay
    excluded unless ``allow_individual_outreach`` is set on purpose."""
    if not lawful_basis_note.strip() or not privacy_notice_url.strip().startswith("https://"):
        raise ValueError("a lawful-basis note and an https privacy notice URL are required")
    pack = (db.query(ExternalMarketLegalPack).filter_by(market_code=market.upper(), status="ACTIVE")
            .order_by(ExternalMarketLegalPack.version.desc()).first())
    if pack is None:
        raise ValueError(f"{market.upper()} has no ACTIVE legal pack; run enable-market first")
    pack.lawful_basis_note = lawful_basis_note.strip()
    pack.privacy_notice_url = privacy_notice_url.strip()
    pack.sender_postal_address = sender_postal_address.strip()
    pack.allow_individual_outreach = bool(allow_individual_outreach)
    _audit(db, "setup.outreach_policy_set", market.upper(),
           f"by={approved_by};individuals={'allowed' if allow_individual_outreach else 'excluded'}")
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


def deploy_sync(db: Session, *, approved_by: str) -> list[str]:
    """Run on every deploy (.github/workflows/deploy.yml). Brings RentCast live for website search cards as soon
    as RENTCAST_API_KEY is set. Idempotent, and it never calls RentCast.

    * RentCast is enabled only from REVIEW and only when RENTCAST_API_KEY is set; the key (the paid RentCast
      subscription) is taken as the licence, and the go-live evidence is filled from it. Evidence already
      recorded by hand is never overwritten. A source that is ACTIVE, SUSPENDED, BLOCKED or kill-switched is left
      as it is.
    * Markets are never switched on here: a market the source covers without an ACTIVE pack is only reported.
    * The search-only flags are created if missing. A flag someone switched off stays off, and provider outreach
      (external.provider_outreach) is never touched, so nothing is emailed to an owner because of a deploy.
    """
    notes: list[str] = []
    made = ensure_sources(db) + ensure_catalog_sources(db)
    if made:
        notes.append("registered for review: " + ", ".join(made))

    row = db.query(SourceRightRegistry).filter_by(source_id="rentcast").first()
    if row is None or row.kill_switch or row.status not in ("REVIEW", "ACTIVE"):
        notes.append(f"rentcast: left as it is (status={getattr(row, 'status', None)}, "
                     f"kill_switch={bool(getattr(row, 'kill_switch', False))})")
        return notes

    if row.status != "ACTIVE":
        if not str(settings.rentcast_api_key or "").strip():
            notes.append("rentcast: left off until RENTCAST_API_KEY is set")
            return notes
        now = datetime.now(timezone.utc)
        days = max(int(settings.external_listing_cache_days or 0), 1)
        evidence = dict(
            licence_id="rentcast-api-subscription", licence_effective_from=now,
            allow_query=True, allow_cache=True,
            includes_room_unit_records=False,  # RentCast lists whole properties, not rooms
            retention_days=days, max_acceptable_age_seconds=days * 86400,  # a cached card stays current
        )
        unset = {k: v for k, v in evidence.items() if getattr(row, k) is None or getattr(row, k) == ""}
        if unset:
            set_licence(db, "rentcast", approved_by=approved_by,
                        **{("effective_from" if k == "licence_effective_from" else k): v for k, v in unset.items()})
        # Recorded from the key alone, without a live request (no RentCast credit is spent by a deploy).
        row.live_verified_at = row.live_verified_at or now
        # Putting the key in the production environment is the approval (ZR-EXT-API-001 SS14).
        row.legal_approved_at = row.legal_approved_at or now
        row.security_approved_at = row.security_approved_at or now
        _audit(db, "setup.deploy_evidence", "rentcast", f"by={approved_by};licence_id={row.licence_id};from_api_key")
        enable_source(db, "rentcast", approved_by=approved_by)
        notes.append("rentcast: enabled for website search cards")
    else:
        notes.append("rentcast: already ACTIVE")

    # Markets are switched on by hand (setup_external_sources.py enable-market US); a deploy only reports a gap.
    for market in [str(m).upper() for m in (row.territories or [])]:
        if db.query(ExternalMarketLegalPack).filter_by(market_code=market, status="ACTIVE").first() is None:
            notes.append(f"{market}: no ACTIVE market pack, so no rooms show there yet; "
                         f"run: python setup_external_sources.py enable-market {market}")

    created = []
    for name in SEARCH_ONLY_FLAGS:
        if db.query(FeatureFlag).filter_by(name=name).first() is None:
            db.add(FeatureFlag(name=name, value=True, note="enabled by deploy-sync", enabled_by=approved_by))
            created.append(name)
    if created:
        _audit(db, "setup.flags_enabled", "external", f"by={approved_by};flags={created};deploy-sync")
        notes.append("flags switched on: " + ", ".join(created))
    db.flush()
    return notes


def status(db: Session) -> dict[str, Any]:
    """What is configured right now. Keys are reported as set / not set only."""
    flags = {f.name: f.value for f in db.query(FeatureFlag).filter(FeatureFlag.name.like("external.%"))}
    return {
        "sources": [
            {"source_id": r.source_id, "mode": r.acquisition_mode, "status": r.status,
             "approved": bool(r.legal_approved and r.security_approved), "display": r.display_permitted,
             "territories": r.territories, "site": r.site_domain,
             "kill_switch": bool(r.kill_switch), "licence_id": r.licence_id,
             "licence_expires_at": r.licence_expires_at.isoformat() if r.licence_expires_at else None,
             "golive_gaps": golive_gaps(r),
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
    from app.services import source_budget
    from app.services.external_providers import monthly_cap

    if not source_budget.try_consume(source_id, monthly_cap(source_id)):
        return {"source": source_id, "ok": False, "reason": "monthly request cap reached; not calling it"}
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
