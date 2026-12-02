"""Operator API for location-based verification of an external candidate (ZR-EXT-DQ-001 SS7.1).

    POST /internal/v1/external-candidates/{id}/location/geocode      geocode the address, record EXACT / FUZZY evidence
    POST /internal/v1/external-candidates/{id}/location/evidence     record a provider-linked proof (authority document,
                                                                    authenticated viewing, geotagged capture, room link)
    GET  /internal/v1/external-candidates/{id}/location              state, reasons, public precision (no private point)
    GET  /internal/v1/external-candidates/location-summary           counts by state, for the G03 sample

Same access as the certification API: ``X-Operator-Token`` (SOURCE_OPERATOR_TOKEN) and a named ``X-Actor``; writes
need an ``Idempotency-Key``. A geocode uses map quota, so it only runs when asked.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.routes.provider_certifications import Caller, _write, caller
from app.db.session import get_db
from app.models.external_search import ExternalOpportunity
from app.services import external_location_verification as locv

router = APIRouter(prefix="/internal/v1/external-candidates", tags=["external-location"])


class EvidenceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    artifact_ref: str = Field(min_length=1, max_length=500)


class GeocodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _opp(db: Session, opportunity_id: int) -> ExternalOpportunity:
    opp = db.get(ExternalOpportunity, opportunity_id)
    if opp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "CANDIDATE_NOT_FOUND")
    return opp


@router.get("/location-summary")
def location_summary(db: Session = Depends(get_db), who: Caller = Depends(caller)) -> dict:
    return {"byState": locv.summary(db)}


@router.get("/{opportunity_id}/location")
def get_location(opportunity_id: int, db: Session = Depends(get_db), who: Caller = Depends(caller)) -> dict:
    opp = _opp(db, opportunity_id)
    return {**locv.describe_location(db, opp), "crossListingConflicts": locv.cross_listing_conflicts(db, opp)}


@router.post("/{opportunity_id}/location/geocode")
def geocode(opportunity_id: int, body: GeocodeBody, db: Session = Depends(get_db), who: Caller = Depends(caller),
            idempotency_key: str | None = Header(default=None)) -> dict:
    opp = _opp(db, opportunity_id)

    def run() -> dict:
        row = locv.verify_geocode(db, opp, actor=who.actor)
        return {"id": opportunity_id, "kind": row.kind, "result": row.result, "reasons": row.reasons,
                "state": locv.location_state(db, opp)[0]}
    return _write(db, who, "location_geocode", opportunity_id, idempotency_key, body, run)


@router.post("/{opportunity_id}/location/evidence", status_code=status.HTTP_201_CREATED)
def add_evidence(opportunity_id: int, body: EvidenceBody, db: Session = Depends(get_db), who: Caller = Depends(caller),
                 idempotency_key: str | None = Header(default=None)) -> dict:
    opp = _opp(db, opportunity_id)

    def run() -> dict:
        try:
            row = locv.record_provider_evidence(db, opp, kind=body.kind, artifact_ref=body.artifact_ref, actor=who.actor)
        except ValueError as exc:
            from app.services.provider_certification import CertificationError

            raise CertificationError("EVIDENCE_REFUSED", str(exc))
        return {"id": opportunity_id, "kind": row.kind, "result": row.result, "state": locv.location_state(db, opp)[0]}
    return _write(db, who, "location_evidence", opportunity_id, idempotency_key, body, run)
