"""Zoiko-owned release decision API (ZR-EXT-GATE-003 SS19.1).

    POST /internal/v1/provider-certifications                              open a certification
    POST /internal/v1/provider-certifications/{id}/assess                  record gates/metrics/rights, return the assessment
    GET  /internal/v1/provider-certifications/{id}/evidence                manifest, signatures, assessment
    POST /internal/v1/provider-certifications/{id}/evidence                add an E01-E11 artifact
    POST /internal/v1/provider-certifications/{id}/signoffs                one signature per required role
    POST /internal/v1/provider-certifications/{id}/decision                the Global CTO release decision
    POST /internal/v1/provider-certifications/{id}/suspend                 immediate suspension
    POST /internal/v1/provider-certifications/{id}/recertify               never automatic reinstatement
    GET  /internal/v1/provider-feeds/{feed_id}/health                      read-only health and blockers

Service access only: every call needs ``X-Operator-Token`` equal to SOURCE_OPERATOR_TOKEN (the route is
off while it is unset) and a named ``X-Actor``. Writes need an ``Idempotency-Key`` and leave an immutable
receipt. This API records evidence and decisions made by the named release owners; it is not a
user-decision route and it never approves a renter's, host's or provider's own choices.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models.external_certification import CertificationReceipt, CertificationSignoff, ProviderCertification
from app.services import certification_runtime, provider_certification as pc
from app.services.external_providers import monthly_cap
from app.services.certification_metrics import sample_report, suppression_report

router = APIRouter(prefix="/internal/v1", tags=["provider-certification"])


class Caller:
    def __init__(self, actor: str) -> None:
        self.actor = actor


def caller(x_operator_token: str | None = Header(default=None), x_actor: str | None = Header(default=None)) -> Caller:
    expected = settings.source_operator_token
    if not expected or not x_operator_token or not hmac.compare_digest(x_operator_token, expected):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "OPERATOR_TOKEN_REQUIRED")
    actor = (x_actor or "").strip()
    if not actor:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "ACTOR_REQUIRED")
    return Caller(actor[:120])


class CreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: str = Field(min_length=1, max_length=100)
    feed_id: str = Field(min_length=1, max_length=100)
    market_code: str = Field(min_length=2, max_length=8)
    legal_entity_id: str | None = None
    api_version: str | None = None
    geographic_scope: list[str] = []
    capability_scope: list[str] = []
    permitted_unit_types: list[str] = []
    allowed_purposes: list[str] = []
    allowed_channels: list[str] = []
    display_surfaces: list[str] = []
    contract_version: str = ""
    environment: str = "PRODUCTION"


class AssessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int | None = None
    gates: dict[str, dict[str, str]] = {}  # {"G01": {"result": "PASS", "reference": "E02"}}
    rights_matrix: dict[str, Any] | None = None
    rights_version: str | None = None
    dimension_scores: dict[str, Any] | None = None
    sample_counts: dict[str, Any] | None = None
    metrics_window_start: datetime | None = None
    metrics_window_end: datetime | None = None
    source_schema_version: str | None = None
    lifecycle_state: str | None = None


class EvidenceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    artifact_ref: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=1, max_length=2_000_000)


class SignoffBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str
    signer_ref: str = Field(min_length=1, max_length=120)
    decision: str
    reference: str = Field(min_length=1, max_length=200)


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str
    approved_scope: list[str] = []
    expires_at: datetime | None = None
    conditions: str | None = None


class SuspendBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=200)
    trigger: str | None = None
    revoke: bool = False


class RecertifyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    regression_pack_ref: str
    legal_evidence_ref: str
    trust_evidence_ref: str


def _cert_view(cert: ProviderCertification) -> dict[str, Any]:
    return {
        "id": cert.id, "provider_id": cert.provider_id, "feed_id": cert.feed_id, "market_code": cert.market_code,
        "lifecycle_state": cert.lifecycle_state, "decision_class": cert.decision_class, "cycle": cert.cycle,
        "version": cert.version, "gate_results": pc.normalise_gates(cert.gate_results), "score": cert.score_0_to_100,
        "approved_scope": cert.approved_scope or [], "expires_at": cert.expires_at.isoformat() if cert.expires_at else None,
        "evidence_manifest_hash": cert.evidence_manifest_hash, "suspension_reason": cert.suspension_reason,
        "etag": f'"{cert.id}-{cert.version}"',
    }


def _load(db: Session, certification_id: int) -> ProviderCertification:
    try:
        return pc.get_certification(db, certification_id)
    except pc.CertificationError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, exc.code)


def _write(db: Session, who: Caller, action: str, certification_id: int | None, key: str | None, body: BaseModel, fn) -> dict:
    """Run ``fn`` once per Idempotency-Key and keep an immutable receipt of the result."""
    if not key or not 8 <= len(key) <= 120:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "IDEMPOTENCY_KEY_REQUIRED")
    request_hash = hashlib.sha256(json.dumps([action, certification_id, body.model_dump(mode="json")], sort_keys=True).encode()).hexdigest()
    prior = db.query(CertificationReceipt).filter_by(idempotency_key=key).first()
    if prior is not None:
        if prior.request_hash != request_hash:
            raise HTTPException(status.HTTP_409_CONFLICT, "IDEMPOTENCY_KEY_REUSED")
        return {**prior.result, "replayed": True}
    try:
        result = fn()
    except pc.CertificationError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, {"refused": exc.code, "detail": str(exc)})
    try:
        db.add(CertificationReceipt(idempotency_key=key, certification_id=certification_id or result.get("id"), action=action,
                                    request_hash=request_hash, result=json.loads(json.dumps(result, default=str)), actor=who.actor))
        db.commit()
    except IntegrityError:
        db.rollback()  # a concurrent call with the same key won
        prior = db.query(CertificationReceipt).filter_by(idempotency_key=key).first()
        if prior is not None and prior.request_hash == request_hash:
            return {**prior.result, "replayed": True}
        raise HTTPException(status.HTTP_409_CONFLICT, "IDEMPOTENCY_KEY_REUSED")
    return result


@router.post("/provider-certifications", status_code=status.HTTP_201_CREATED)
def create(body: CreateBody, db: Session = Depends(get_db), who: Caller = Depends(caller),
           idempotency_key: str | None = Header(default=None)) -> dict:
    def run() -> dict:
        fields = body.model_dump(exclude={"provider_id", "feed_id", "market_code"})
        try:
            cert = pc.create_certification(db, provider_id=body.provider_id, feed_id=body.feed_id,
                                           market_code=body.market_code, actor=who.actor, **fields)
        except IntegrityError:
            db.rollback()
            raise pc.CertificationError("ALREADY_EXISTS", "this provider, feed, market, environment and contract is already registered")
        return _cert_view(cert)
    return _write(db, who, "create", None, idempotency_key, body, run)


@router.post("/provider-certifications/{certification_id}/assess")
def assess(certification_id: int, body: AssessBody, db: Session = Depends(get_db), who: Caller = Depends(caller),
           idempotency_key: str | None = Header(default=None)) -> dict:
    cert = _load(db, certification_id)

    def run() -> dict:
        if body.rights_matrix is not None:
            if not body.rights_version:
                raise pc.CertificationError("RIGHTS_VERSION_REQUIRED")
            pc.set_rights_matrix(db, cert, body.rights_matrix, rights_version=body.rights_version, actor=who.actor,
                                 expected_version=body.expected_version)
        for gate, entry in body.gates.items():
            pc.set_gate(db, cert, gate, entry.get("result", ""), actor=who.actor, reference=entry.get("reference", ""),
                        expected_version=None)
        if body.dimension_scores is not None or body.sample_counts is not None:
            pc.set_metrics(db, cert, dimension_scores=body.dimension_scores, sample_counts=body.sample_counts,
                           window_start=body.metrics_window_start, window_end=body.metrics_window_end, actor=who.actor)
        if body.source_schema_version:
            cert.source_schema_version = body.source_schema_version
        if body.lifecycle_state:
            pc.transition(db, cert, body.lifecycle_state, actor=who.actor)
        evidence = [e.code for e in pc._current_evidence(db, cert)]
        a = pc.assess(cert, evidence)
        return {**_cert_view(cert), "assessment": a.as_dict(), "metrics": sample_report(cert.sample_counts)}
    return _write(db, who, "assess", certification_id, idempotency_key, body, run)


@router.get("/provider-certifications/{certification_id}/evidence")
def evidence(certification_id: int, db: Session = Depends(get_db), who: Caller = Depends(caller)) -> dict:
    cert = _load(db, certification_id)
    rows = pc._current_evidence(db, cert)
    signed = db.query(CertificationSignoff).filter_by(certification_id=cert.id, cycle=cert.cycle).all()
    a = pc.assess(cert, [r.code for r in rows])
    return {
        **_cert_view(cert),
        "manifest": [{"code": r.code, "owner": r.owner_role, "artifact_ref": r.artifact_ref, "content_hash": r.content_hash,
                      "recorded_by": r.recorded_by} for r in rows],
        "missing_for_ga": [c for c in pc.GA_EVIDENCE if c not in {r.code for r in rows}],
        "signoffs": [{"role": s.role, "decision": s.decision, "reference": s.reference, "signer": s.signer_ref,
                      "current": s.manifest_hash == cert.evidence_manifest_hash} for s in signed],
        "missing_signers": [r for r in pc.SIGNER_ROLES if r not in pc.valid_signoffs(db, cert)],
        "assessment": a.as_dict(),
    }


@router.post("/provider-certifications/{certification_id}/evidence", status_code=status.HTTP_201_CREATED)
def add_evidence(certification_id: int, body: EvidenceBody, db: Session = Depends(get_db), who: Caller = Depends(caller),
                 idempotency_key: str | None = Header(default=None)) -> dict:
    cert = _load(db, certification_id)

    def run() -> dict:
        row = pc.record_evidence(db, cert, code=body.code, artifact_ref=body.artifact_ref, content=body.content, actor=who.actor)
        return {"id": cert.id, "code": row.code, "content_hash": row.content_hash, "manifest_hash": cert.evidence_manifest_hash}
    return _write(db, who, "evidence", certification_id, idempotency_key, body, run)


@router.post("/provider-certifications/{certification_id}/signoffs", status_code=status.HTTP_201_CREATED)
def signoff(certification_id: int, body: SignoffBody, db: Session = Depends(get_db), who: Caller = Depends(caller),
            idempotency_key: str | None = Header(default=None)) -> dict:
    cert = _load(db, certification_id)

    def run() -> dict:
        row = pc.sign(db, cert, role=body.role, signer_ref=body.signer_ref, decision=body.decision, reference=body.reference)
        return {"id": cert.id, "role": row.role, "decision": row.decision, "manifest_hash": row.manifest_hash}
    return _write(db, who, "signoff", certification_id, idempotency_key, body, run)


@router.post("/provider-certifications/{certification_id}/decision")
def decision(certification_id: int, body: DecisionBody, db: Session = Depends(get_db), who: Caller = Depends(caller),
             idempotency_key: str | None = Header(default=None)) -> dict:
    cert = _load(db, certification_id)

    def run() -> dict:
        signed = pc.valid_signoffs(db, cert).get("GLOBAL_CTO")
        if body.decision != pc.NO_GO and (signed is None or signed.signer_ref != who.actor):
            raise pc.CertificationError("CTO_SIGNATURE_REQUIRED", "the decision is made by the signed Global CTO")
        pc.decide(db, cert, decision=body.decision, approved_scope=body.approved_scope, decided_by=who.actor,
                  expires_at=body.expires_at, conditions=body.conditions)
        return _cert_view(cert)
    return _write(db, who, "decision", certification_id, idempotency_key, body, run)


@router.post("/provider-certifications/{certification_id}/suspend")
def suspend(certification_id: int, body: SuspendBody, db: Session = Depends(get_db), who: Caller = Depends(caller),
            idempotency_key: str | None = Header(default=None)) -> dict:
    cert = _load(db, certification_id)

    def run() -> dict:
        if body.trigger and body.trigger not in pc.IMMEDIATE_TRIGGERS:
            raise pc.CertificationError("UNKNOWN_TRIGGER", body.trigger)
        pc.suspend(db, cert, reason=body.reason, actor=who.actor, trigger=body.trigger, revoke=body.revoke)
        return _cert_view(cert)
    return _write(db, who, "suspend", certification_id, idempotency_key, body, run)


@router.post("/provider-certifications/{certification_id}/recertify")
def recertify(certification_id: int, body: RecertifyBody, db: Session = Depends(get_db), who: Caller = Depends(caller),
              idempotency_key: str | None = Header(default=None)) -> dict:
    cert = _load(db, certification_id)

    def run() -> dict:
        pc.recertify(db, cert, regression_pack_ref=body.regression_pack_ref, legal_evidence_ref=body.legal_evidence_ref,
                     trust_evidence_ref=body.trust_evidence_ref, actor=who.actor)
        return _cert_view(cert)
    return _write(db, who, "recertify", certification_id, idempotency_key, body, run)


@router.get("/provider-feeds/{feed_id}/health")
def feed_health(feed_id: str, db: Session = Depends(get_db), who: Caller = Depends(caller)) -> dict:
    certs = db.query(ProviderCertification).filter_by(feed_id=feed_id).order_by(ProviderCertification.id).all()
    if not certs:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "FEED_NOT_FOUND")
    return {
        "feed_id": feed_id,
        "certifications": [
            {**_cert_view(c), "blockers": pc.evaluate_enable(c, "DISPLAY", c.market_code, flags_on=None),
             "metrics": sample_report(c.sample_counts)}
            for c in certs
        ],
        "suppression": suppression_report(db, certs[0].provider_id),
        "last_fetch_complete": certification_runtime.last_fetch_complete(certs[0].provider_id),
        "budget_alert": certification_runtime.budget_alert(certs[0].provider_id, monthly_cap(certs[0].provider_id)),
    }
