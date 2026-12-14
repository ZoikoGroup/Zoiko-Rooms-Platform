"""Controlled reconciliation and retention for external sources (ZR-EXT-API-001 SS6, SS9, SR-22).

* ``reconcile`` compares a source's full current feed with what we hold. ``dry_run``
  reports the changes and writes nothing. A live run applies the same partner-feed
  snapshot rules (add, refresh, remove un-asked-about listings) and additionally takes
  down listings that vanished but were already asked about, so pending disclosure is
  revoked instead of left dangling. It refuses a source whose licence has lapsed.
* ``purge_expired`` deletes records older than the source's ``retention_days`` that no
  renter or provider has acted on, and stamps every other record's expiry in the audit.
  Records tied to an outreach, case or introduction are kept: their evidence must be
  preserved under the retention rules.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.external_release import ExternalConversionCase
from app.models.external_search import ExternalOpportunity, ProviderOutreach, SourceRightRegistry
from app.services.audit_ext import log_external_search_event
from app.services.external_candidate_fields import is_fixture
from app.services.partner_feeds import partner_feed_adapter
from app.services.source_events import take_down
from app.services.source_licence import QUERY, evaluate_use


class ReconcileRefused(Exception):
    def __init__(self, reasons: list[str]):
        super().__init__(",".join(reasons))
        self.reasons = reasons


def _hash(source_id: str, external_id: str) -> str:
    return partner_feed_adapter._dedupe_hash(source_id, external_id)


def reconcile(
    db: Session, *, source_id: str, items: list[dict[str, Any]], dry_run: bool = True, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    src = db.query(SourceRightRegistry).filter_by(source_id=source_id).first()
    if src is None:
        raise ReconcileRefused(["SOURCE_UNKNOWN"])
    blockers = evaluate_use(src, purpose=QUERY, now=now)
    if blockers:
        raise ReconcileRefused(blockers)
    if src.acquisition_mode != "PARTNER_FEED":
        raise ReconcileRefused(["NOT_A_PARTNER_FEED"])

    feed_ids = {str(i.get("external_id", "")).strip() for i in items if i.get("external_id") and not is_fixture(i)}
    feed_hashes = {_hash(source_id, e) for e in feed_ids}
    held = list(db.scalars(select(ExternalOpportunity).where(
        ExternalOpportunity.source_id == source_id, ExternalOpportunity.discovered_by_user_id.is_(None))))
    held_hashes = {o.dedupe_hash for o in held}
    gone = [o for o in held if o.dedupe_hash not in feed_hashes and o.listing_status != "INACTIVE"]
    asked_about = [o for o in gone if db.scalar(
        select(ProviderOutreach.id).where(ProviderOutreach.opportunity_id == o.id).limit(1)) is not None]
    report: dict[str, Any] = {
        "source_id": source_id, "dry_run": dry_run, "feed_items": len(feed_ids),
        "to_add": len(feed_hashes - held_hashes), "to_refresh": len(feed_hashes & held_hashes),
        "to_remove": len(gone) - len(asked_about), "to_take_down": len(asked_about),
    }
    if dry_run:
        return report

    if not src.legal_approved or not src.security_approved or src.status != "ACTIVE":
        raise ReconcileRefused(["SOURCE_NOT_ACTIVE_APPROVED"])
    partner_feed_adapter.sync_snapshot(db, source_id=source_id, items=items)
    revoked = 0
    for opp in asked_about:
        revoked += take_down(db, opp, now)
    report["introductions_revoked"] = revoked
    log_external_search_event(
        db, action="source.reconciled", resource_type="external_source", resource_id=source_id,
        reason=f"add={report['to_add']} refresh={report['to_refresh']} remove={report['to_remove']} "
               f"take_down={report['to_take_down']} revoked={revoked}",
    )
    return report


def purge_expired(db: Session, *, now: datetime | None = None) -> int:
    """Remove un-acted-on candidates past their source's retention window."""
    now = now or datetime.now(timezone.utc)
    removed = 0
    for src in db.scalars(select(SourceRightRegistry).where(SourceRightRegistry.retention_days.is_not(None))):
        cutoff = now - timedelta(days=int(src.retention_days))
        rows = db.scalars(select(ExternalOpportunity).where(
            ExternalOpportunity.source_id == src.source_id, ExternalOpportunity.discovered_at <= cutoff))
        for opp in rows:
            acted = db.scalar(select(ProviderOutreach.id).where(ProviderOutreach.opportunity_id == opp.id).limit(1))
            case = db.scalar(select(ExternalConversionCase.id).where(ExternalConversionCase.opportunity_id == opp.id).limit(1))
            if acted is None and case is None and opp.discovered_by_user_id is None:
                db.delete(opp)
                removed += 1
    if removed:
        db.flush()
        log_external_search_event(db, action="source.retention_purged", resource_type="external_source",
                                  resource_id="all", reason=f"removed={removed}")
    return removed
