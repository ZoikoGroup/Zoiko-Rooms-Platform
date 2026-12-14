"""Server-only external discovery jobs (ZR-EXT-API-001 SS9).

* ``POST /api/external-discovery/jobs`` -- run external discovery for a search that has a valid,
  unexpired internal-zero proof. Idempotent on ``idempotency_key``.
* ``GET  /api/external-discovery/jobs/{id}`` -- job state and coarse counts only.

Both need the server's shared token (PUBLIC_SEARCH_SERVICE_TOKEN); with none configured they are
off. Neither ever returns a provider contact, a source secret or a renter identity.
"""

from __future__ import annotations

import hmac
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models.external_release import ExternalDiscoveryJob, InternalSearchProof
from app.services.external_candidate_gate import filter_external
from app.services.external_events import emit
from app.services.external_providers import normalize_country
from app.services.feature_flags import is_enabled
from app.services.search_orchestrator import SearchQuery, orchestrator
from app.services.search_proof import ZeroMatchProof, verify_zero_match, web_criteria

router = APIRouter(prefix="/api/external-discovery/jobs", tags=["external-discovery-jobs"])


def _require_server(token: str | None) -> None:
    expected = settings.public_search_service_token
    if not expected or not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "SERVER_TOKEN_REQUIRED")


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str = Field(..., min_length=8, max_length=80)
    search_id: str = Field(..., min_length=3, max_length=40)
    city: str = Field(..., min_length=1, max_length=120)
    country: str = Field(..., min_length=1, max_length=80)
    q: str | None = Field(default=None, max_length=200)
    min_price: int | None = Field(default=None, ge=0)
    max_price: int | None = Field(default=None, ge=0)
    room_type: str | None = Field(default=None, max_length=60)


def _view(job: ExternalDiscoveryJob) -> dict:
    return {
        "job_id": job.id, "status": job.status, "blocked_reason": job.blocked_reason,
        "candidate_count": job.candidate_count, "source_counts": job.source_counts or {},
        "dropped_counts": job.dropped_counts or {}, "market_code": job.market_code,
    }


def _blocked(db: Session, job: ExternalDiscoveryJob, reason: str) -> dict:
    job.status, job.blocked_reason, job.completed_at = "BLOCKED", reason, datetime.now(timezone.utc)
    emit(db, "source_access_denied", trace_id=job.id, market=job.market_code, actor="system",
         resource_type="discovery_job", resource_id=job.id, detail=f"reason={reason}")
    db.commit()
    return _view(job)


@router.post("")
def create_job(payload: JobRequest, db: Session = Depends(get_db), x_service_token: str | None = Header(default=None)) -> dict:
    _require_server(x_service_token)
    existing = db.query(ExternalDiscoveryJob).filter_by(idempotency_key=payload.idempotency_key).first()
    if existing is not None:
        return _view(existing)  # a retry never runs discovery twice
    query = SearchQuery(q=payload.q, city=payload.city.strip(), country=payload.country.strip(),
                        min_price=payload.min_price, max_price=payload.max_price, room_type=payload.room_type,
                        limit_internal=20, limit_external=10)
    job = ExternalDiscoveryJob(id=str(uuid4()), idempotency_key=payload.idempotency_key, search_id=payload.search_id,
                               market_code=normalize_country(query.country), status="QUEUED")
    db.add(job)
    db.flush()

    row = db.query(InternalSearchProof).filter_by(search_id=payload.search_id).first()
    if row is None or row.eligible_count != 0:
        return _blocked(db, job, "NO_INTERNAL_ZERO_PROOF")
    proof = ZeroMatchProof(row.search_id, row.filter_hash, row.snapshot_version, 0, row.checked_at, row.signature)
    if proof.checked_at.tzinfo is None:  # SQLite (tests) returns naive datetimes
        proof = ZeroMatchProof(proof.search_id, proof.filter_hash, proof.snapshot_version, 0,
                               proof.checked_at.replace(tzinfo=timezone.utc), proof.signature)
    if not verify_zero_match(proof, web_criteria(query)):
        return _blocked(db, job, "ZERO_PROOF_INVALID_OR_EXPIRED")
    if not (is_enabled(db, "external.search_fallback") and is_enabled(db, "external.public_search_fallback")):
        return _blocked(db, job, "EXTERNAL_DISCOVERY_DISABLED")

    try:
        result = orchestrator.search(db, query, correlation_id=job.id, allow_external=True, public_visitor=True)
        gate = filter_external(result.discovery.external_matches, result.external_private)
    except Exception:  # noqa: BLE001 -- a failed run is a failed job, never "no rooms"
        db.rollback()
        job = db.query(ExternalDiscoveryJob).filter_by(idempotency_key=payload.idempotency_key).first() or job
        job.status, job.blocked_reason = "FAILED", "DISCOVERY_ERROR"
        db.add(job)
        db.commit()
        return _view(job)
    counts: dict[str, int] = {}
    for card in gate.cards:
        counts[str(card.source_id)] = counts.get(str(card.source_id), 0) + 1
    dropped: dict[str, int] = {}
    for _, reason in gate.dropped:
        code = reason.split(":")[0]
        dropped[code] = dropped.get(code, 0) + 1
    job.status, job.candidate_count = "COMPLETED", len(gate.cards)
    job.source_counts, job.dropped_counts, job.completed_at = counts, dropped, datetime.now(timezone.utc)
    emit(db, "external_discovery_requested", trace_id=job.id, market=job.market_code, actor="system",
         resource_type="discovery_job", resource_id=job.id, detail=f"candidates={job.candidate_count}")
    db.commit()
    return _view(job)


@router.get("/{job_id}")
def get_job(job_id: str, db: Session = Depends(get_db), x_service_token: str | None = Header(default=None)) -> dict:
    _require_server(x_service_token)
    job = db.get(ExternalDiscoveryJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "JOB_NOT_FOUND")
    return _view(job)
