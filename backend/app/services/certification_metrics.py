"""Operational measures for certified providers (ZR-EXT-GATE-003 SS7.1, SS13.1, SS16).

Everything here reads what was recorded and reports it; nothing certifies. A measure with no data is
None, never zero, so an empty dashboard cannot look like a clean one.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.external_search import SourceEventReceipt
from app.services.provider_certification import (
    FALSE_AVAILABLE_TARGET, ROOM_PRECISION_TARGET, false_available_rate, percentile, room_precision,
    zero_failure_upper_bound,
)

SUPPRESSION_P95_TARGET_SECONDS = 300  # SS7.1: p95 <= 5 minutes from a received invalidation to public suppression


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator <= 0 else numerator / denominator


def suppression_latencies(db: Session, source_id: str | None = None, since: datetime | None = None) -> list[float]:
    """Seconds from Zoiko receiving an authoritative withdrawal to it being suppressed publicly. Only events
    Zoiko actually received count: the source's own detection delay is not Zoiko processing time (SS7.1)."""
    query = db.query(SourceEventReceipt).filter(SourceEventReceipt.public_suppressed_at.isnot(None))
    if source_id:
        query = query.filter(SourceEventReceipt.source_id == source_id)
    if since:
        query = query.filter(SourceEventReceipt.received_at >= since)
    out = []
    for row in query:
        received, suppressed = _aware(row.received_at), _aware(row.public_suppressed_at)
        if received and suppressed:
            out.append(max((suppressed - received).total_seconds(), 0.0))
    return out


def suppression_report(db: Session, source_id: str | None = None, days: int = 30) -> dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    latencies = suppression_latencies(db, source_id, since)
    p95 = percentile(latencies, 95)
    return {"events": len(latencies), "p95_seconds": p95, "target_seconds": SUPPRESSION_P95_TARGET_SECONDS,
            "within_target": None if p95 is None else p95 <= SUPPRESSION_P95_TARGET_SECONDS}


def sample_report(sample: dict[str, Any] | None) -> dict[str, Any]:
    """SS13.1 core quantitative metrics from a recorded sample. Missing denominators give None."""
    s = sample or {}
    audited = int(s.get("audited_confirmed_available") or s.get("confirmed_availability_observations") or 0)
    contradicted = int(s.get("false_available_count") or 0)
    precision = room_precision(int(s.get("validated_rooms") or 0), int(s.get("auto_labelled_rooms") or 0))
    false_rate = false_available_rate(contradicted, audited)
    return {
        "live_source_authenticity": ratio(int(s.get("production_proven_samples") or 0), int(s.get("audited_samples") or 0)),
        "room_precision": precision, "room_precision_meets_target": None if precision is None else precision >= ROOM_PRECISION_TARGET,
        "usable_lawful_contact_coverage": ratio(int(s.get("lawful_contactable_counterparties") or 0), int(s.get("eligible_distinct_units") or 0)),
        "provider_authority": ratio(int(s.get("valid_authority_checks") or 0), int(s.get("records_promoted_verified") or 0)),
        "false_available_rate": false_rate,
        "false_available_upper_bound_95": zero_failure_upper_bound(audited) if contradicted == 0 else None,
        "false_available_meets_objective": None if false_rate is None else (contradicted == 0 and
            (zero_failure_upper_bound(audited) or 1) <= FALSE_AVAILABLE_TARGET),
        "fallback_correctness_violations": ratio(int(s.get("unauthorized_external_fallbacks") or 0), int(s.get("internal_search_sessions") or 0)),
        "pagination_completeness": ratio(int(s.get("complete_slices") or 0), int(s.get("required_slices") or 0)),
        "pii_disclosure_bypass": ratio(int(s.get("unapproved_deliveries") or 0), int(s.get("deliveries") or 0)),
        "license_expirations_ignored": ratio(int(s.get("uses_after_revocation") or 0), int(s.get("revoked_contexts") or 0)),
    }
