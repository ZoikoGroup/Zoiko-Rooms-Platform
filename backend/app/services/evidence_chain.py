"""Verify the tamper-evident chain that holds the external-search evidence (ZR-EXT-API-001 SS6).

Every external event (introduction released, denied, redeemed, source takedown, agreement
executed) is written to the shared append-only audit chain, where each row's hash covers the
previous row's hash. ``verify_chain`` recomputes it and names the first row that was altered,
removed or reordered. Rows from before the chain existed (no hash) are skipped, as the chain
itself does.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crud.audit import _compute_new_hash
from app.models.audit import AuditEvent


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    checked: int
    first_bad_id: int | None = None
    reason: str | None = None


def verify_chain(db: Session, *, limit: int | None = None) -> ChainReport:
    """Check the most recent ``limit`` chained rows (all when None), oldest first."""
    stmt = select(AuditEvent).where(AuditEvent.new_hash.is_not(None)).order_by(AuditEvent.id)
    rows = list(db.scalars(stmt))
    if limit:
        rows = rows[-limit:]
    previous_hash = rows[0].previous_hash if rows else None
    for row in rows:
        if row.previous_hash != previous_hash:
            return ChainReport(False, 0, row.id, "LINK_BROKEN")
        if _compute_new_hash(row.previous_hash, row) != row.new_hash:
            return ChainReport(False, 0, row.id, "ROW_ALTERED")
        previous_hash = row.new_hash
    return ChainReport(True, len(rows))
