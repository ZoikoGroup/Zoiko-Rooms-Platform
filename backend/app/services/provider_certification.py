"""Provider certification and production go-live gates (ZR-EXT-GATE-003).

Pure rules first, then the persistence helpers. The invariant the whole module serves: a provider is
usable only for the exact (provider, feed, market, capability, environment, contract) tuple that passed
every applicable hard gate, and anything unknown, expired or missing means DENY.

* ``evaluate_enable`` / ``can_enable`` -- the atomic activation rule (SS19.3). Returns every blocker.
* ``assess`` -- gate logic, weighted score, evidence sufficiency and the decision class the evidence
  supports (SS3, SS13, SS15). A score never waives a gate.
* ``record_evidence`` / ``sign`` / ``decide`` -- the E01-E11 manifest, the nine signatures with
  separation of duties, and the CTO decision (SS17).
* ``suspend`` / ``recertify`` / ``apply_trigger`` -- suspension is immediate, reinstatement is never
  automatic (SS15.3, SS16.3).
* statistics and metric helpers (SS7.2, SS13.1) used by the dashboards and the acceptance tests.

Certification here is an engineering record. It does not make a provider lawful or reliable; it
records that the evidence people signed for exists, and refuses use when it does not.
"""

from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Sequence

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_certification import CertificationEvidence, CertificationSignoff, ProviderCertification
from app.models.external_search import SourceRightRegistry
from app.services.audit_ext import log_external_search_event

# -- vocabulary ----------------------------------------------------------------------------------

PROSPECT, DUE_DILIGENCE, SANDBOX_VALIDATED = "PROSPECT", "DUE_DILIGENCE", "SANDBOX_VALIDATED"
PILOT_INTERNAL, PILOT_RESTRICTED, CERTIFIED = "PILOT_INTERNAL", "PILOT_RESTRICTED", "CERTIFIED"
DEGRADED, SUSPENDED, REVOKED, RETIRED = "DEGRADED", "SUSPENDED", "REVOKED", "RETIRED"
STATES = (PROSPECT, DUE_DILIGENCE, SANDBOX_VALIDATED, PILOT_INTERNAL, PILOT_RESTRICTED, CERTIFIED,
          DEGRADED, SUSPENDED, REVOKED, RETIRED)
ENABLING_STATES = (CERTIFIED, PILOT_RESTRICTED)  # SS19.3
TERMINAL_STATES = (REVOKED, RETIRED)

# Moves a person may request. Suspension and revocation are always allowed from anywhere (see suspend);
# SUSPENDED only leaves through recertify (never automatic).
TRANSITIONS: dict[str, tuple[str, ...]] = {
    PROSPECT: (DUE_DILIGENCE,),
    DUE_DILIGENCE: (SANDBOX_VALIDATED, PILOT_INTERNAL),
    SANDBOX_VALIDATED: (PILOT_INTERNAL,),
    PILOT_INTERNAL: (PILOT_RESTRICTED, CERTIFIED),  # the last two only through ``decide``
    PILOT_RESTRICTED: (CERTIFIED, DEGRADED, PILOT_INTERNAL),
    CERTIFIED: (DEGRADED, PILOT_RESTRICTED),
    DEGRADED: (CERTIFIED, PILOT_RESTRICTED, PILOT_INTERNAL),
    SUSPENDED: (),
    REVOKED: (),
    RETIRED: (),
}

GATES = ("G00", "G01", "G02", "G03", "G04", "G05", "G06", "G07", "G08", "G09")
GATE_PASS, GATE_FAIL, GATE_UNKNOWN, GATE_NA = "PASS", "FAIL", "UNKNOWN", "NOT_APPLICABLE"
# Gates that may never be marked NOT_APPLICABLE: scope, rights, authenticity, engineering and release.
NEVER_NA = ("G00", "G01", "G02", "G08", "G09")

# SS4.2: ten independently modelled rights; a missing or unknown one is DENY.
CAPABILITIES = ("DISCOVER", "CACHE", "DISPLAY", "DISPLAY_MEDIA", "CONTACT", "NEGOTIATE",
                "ENRICH", "SHARE", "DERIVE", "RETAIN")
LICENSE_FIELD = {
    "DISCOVER": "can_query_production", "CACHE": "can_persist_records", "DISPLAY": "can_display_public",
    "DISPLAY_MEDIA": "can_rehost_or_render_images", "CONTACT": "can_use_provider_contact_for_outreach",
    "NEGOTIATE": "can_solicit_referral_fee", "ENRICH": "can_join_with_other_datasets",
    "SHARE": "can_disclose_source_record_to_partner", "DERIVE": "can_create_derivative_or_train",
    "RETAIN": "retention_period",
}
# Existing feature flags that switch a capability on. A capability with no flag is governed by approval alone.
CAPABILITY_FLAGS: dict[str, tuple[str, ...]] = {
    "DISCOVER": ("external.search_fallback",),
    "DISPLAY": ("external.search_fallback", "external.public_search_fallback"),
    "DISPLAY_MEDIA": ("external.search_fallback", "external.public_search_fallback"),
    "CONTACT": ("external.provider_outreach",),
    "NEGOTIATE": ("external.referral_billing",),
    "SHARE": ("external.referral_billing",),
}

# SS3 weights and SS13 disposition thresholds (proposed Zoiko governance defaults).
WEIGHTS = {"contract": 20, "room_quality": 20, "authority": 15, "availability": 20, "reliability": 15, "sustainability": 10}
GA_SCORE, RESTRICTED_SCORE = 90, 75

NO_GO, INTERNAL_PILOT_GO, RESTRICTED_GO, SCOPED_GA_GO = "NO_GO", "INTERNAL_PILOT_GO", "RESTRICTED_GO", "SCOPED_GA_GO"
DECISIONS = (NO_GO, INTERNAL_PILOT_GO, RESTRICTED_GO, SCOPED_GA_GO)
_RANK = {NO_GO: 0, INTERNAL_PILOT_GO: 1, RESTRICTED_GO: 2, SCOPED_GA_GO: 3}

# SS6.1 pilot protocol and SS7.2 statistics (Zoiko proposals, not guarantees).
MIN_SAMPLE_RECORDS, MIN_SAMPLE_DAYS, MIN_SUBMARKETS = 200, 14, 3
ROOM_PRECISION_TARGET = 0.98
FALSE_AVAILABLE_TARGET = 0.005

# SS17.1 evidence manifest and SS17.2 signers.
EVIDENCE_OWNER = {
    "E01": "ENGINEERING", "E02": "COMMERCIAL", "E03": "ENGINEERING", "E04": "QA", "E05": "TRUST_SAFETY",
    "E06": "PRIVACY_LEGAL", "E07": "FINANCE", "E08": "SECURITY", "E09": "SRE", "E10": "PRODUCT", "E11": "GLOBAL_CTO",
}
EVIDENCE_CODES = tuple(EVIDENCE_OWNER)
GA_EVIDENCE = EVIDENCE_CODES
RESTRICTED_EVIDENCE = ("E01", "E02", "E03", "E06", "E08", "E10", "E11")
SIGNER_ROLES = ("COMMERCIAL", "PRIVACY_LEGAL", "SECURITY", "TRUST_SAFETY", "ENGINEERING", "SRE", "PRODUCT", "QA", "GLOBAL_CTO")

# SS15.3: events that suspend at once without waiting for the periodic review.
IMMEDIATE_TRIGGERS = ("LICENSE_EXPIRED", "LICENSE_AMENDED", "SOURCE_ACCESS_REVOKED", "FRAUDULENT_SOURCE_CONTACT",
                      "LEGAL_TAKEDOWN", "DATA_LEAK", "UNAUTHORIZED_SHARE", "REGULATOR_ADVICE", "CRITICAL_API_CHANGE",
                      "CONTRACT_CHANGE", "FALSE_AVAILABLE_P0")


class CertificationError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _audit(db: Session | None, action: str, cert: Any, reason: str) -> None:
    if db is None:
        return
    log_external_search_event(db, action=f"certification.{action}", resource_type="provider_certification",
                              resource_id=str(_get(cert, "id") or _get(cert, "provider_id") or ""), reason=reason[:480])


# -- rights matrix (SS4.2) -----------------------------------------------------------------------

def right_allowed(cert: Any, capability: str) -> bool:
    """True only when the matrix explicitly allows the capability. Missing, null or unknown = DENY."""
    if capability not in CAPABILITIES:
        return False
    entry = (_get(cert, "rights_matrix") or {}).get(capability)
    if isinstance(entry, dict):
        entry = entry.get("allowed")
    return entry is True


def rights_gaps(cert: Any) -> list[str]:
    """Capabilities with no explicit decision, or an allowed one with no contract text attached (SS4.2)."""
    gaps = []
    matrix = _get(cert, "rights_matrix") or {}
    for cap in CAPABILITIES:
        entry = matrix.get(cap)
        if not isinstance(entry, dict) or entry.get("allowed") is None:
            gaps.append(f"{cap}:UNDECIDED")
        elif entry.get("allowed") is True and not (entry.get("contract_text") and entry.get("counsel_interpretation")):
            gaps.append(f"{cap}:NO_CONTRACT_TEXT")
    return gaps


# -- gates ---------------------------------------------------------------------------------------

def normalise_gates(results: dict[str, Any] | None) -> dict[str, str]:
    out = {}
    for gate in GATES:
        value = str((results or {}).get(gate, GATE_UNKNOWN)).upper()
        if value not in (GATE_PASS, GATE_FAIL, GATE_UNKNOWN, GATE_NA):
            value = GATE_UNKNOWN
        if value == GATE_NA and gate in NEVER_NA:
            value = GATE_UNKNOWN
        out[gate] = value
    return out


def failing_gates(cert: Any, ignore: Sequence[str] = ()) -> list[str]:
    """Every applicable gate that is not PASS. UNKNOWN fails: no evidence is not a pass (SS3 gate logic)."""
    gates = normalise_gates(_get(cert, "gate_results"))
    return [g for g in GATES if g not in ignore and gates[g] not in (GATE_PASS, GATE_NA)]


def all_applicable_hard_gates_passed(cert: Any) -> bool:
    return not failing_gates(cert)


# -- the activation rule (SS19.3) ----------------------------------------------------------------

def _current_environment() -> str:
    return "PRODUCTION" if settings.is_production else "NON_PRODUCTION"


def evaluate_enable(
    cert: Any, capability: str, market: str, now: datetime | None = None, *,
    flags_on: bool | None = None, quarantined: bool = False, policy_allow: bool = True,
    environment: str | None = None,
) -> list[str]:
    """Every reason ``capability`` may not run for ``market`` under ``cert`` (empty list = allowed).

    ``flags_on`` is the resolved feature-flag state (``enabled_by_flags`` supplies it from the database);
    ``quarantined`` is an incident quarantine; ``policy_allow`` is the live rights policy decision.
    """
    now = now or _now()
    if cert is None:
        return ["NO_CERTIFICATION"]  # G00
    blockers: list[str] = []
    state = _get(cert, "lifecycle_state")
    if state not in ENABLING_STATES:
        blockers.append(f"STATE_{state}")
    if str(_get(cert, "market_code") or "").upper() != str(market or "").upper():
        blockers.append("MARKET_MISMATCH")  # C01, cross-region contamination
    if capability not in CAPABILITIES:
        blockers.append("UNKNOWN_CAPABILITY")  # C02
    elif capability not in (_get(cert, "approved_scope") or []):
        blockers.append("CAPABILITY_NOT_APPROVED")
    elif not right_allowed(cert, capability):
        blockers.append("RIGHT_NOT_GRANTED")
    failed = failing_gates(cert)
    if failed:
        blockers.append("GATES_NOT_PASSED:" + ",".join(failed))
    start, end = _aware(_get(cert, "valid_from")), _aware(_get(cert, "expires_at"))
    if start is not None and start > now:
        blockers.append("NOT_EFFECTIVE")
    if end is None:
        blockers.append("NO_EXPIRY")  # every release carries an expiry (SS15.1)
    elif end <= now:
        blockers.append("EXPIRED")
    if _get(cert, "revoked_at") is not None:
        blockers.append("REVOKED")
    env = (environment or _current_environment()).upper()
    cert_env = str(_get(cert, "environment") or "").upper()
    if cert_env != env and not (cert_env == "PRODUCTION" and env == "NON_PRODUCTION"):
        blockers.append("ENVIRONMENT_MISMATCH")  # a sandbox certification never enables production
    if flags_on is False:
        blockers.append("FLAG_OFF")
    if quarantined:
        blockers.append("QUARANTINED")
    if not policy_allow:
        blockers.append("POLICY_DENIED")
    if capability == "NEGOTIATE" and not settings.external_partner_fee_sharing_enabled:
        blockers.append("FEE_SHARING_DISABLED")  # ZR-PAY-CFG-001 stays in force (SS9)
    return blockers


def can_enable(cert: Any, capability: str, market: str, now: datetime | None = None, **kw: Any) -> bool:
    return not evaluate_enable(cert, capability, market, now, **kw)


def enabled_by_flags(db: Session | None, capability: str, market: str) -> bool:
    from app.services.feature_flags import is_enabled

    flags = CAPABILITY_FLAGS.get(capability, ())
    return all(is_enabled(db, f, market=market) for f in flags)


# -- sample statistics (SS6, SS7.2, SS13.1) ------------------------------------------------------

def room_precision(validated_rooms: int, auto_labelled: int) -> float | None:
    return None if auto_labelled <= 0 else validated_rooms / auto_labelled


def false_available_rate(contradicted: int, audited: int) -> float | None:
    return None if audited <= 0 else contradicted / audited


def zero_failure_upper_bound(n: int) -> float | None:
    """One-sided ~95% upper bound on the failure rate after ``n`` independent observations with none failing
    (rule of three). None when there are no observations."""
    return None if n <= 0 else min(1.0, 3.0 / n)


def observations_needed(target_rate: float) -> int:
    """Independent zero-failure observations needed to support ``target_rate`` (0.5% -> 600)."""
    if target_rate <= 0:
        raise ValueError("target_rate must be positive")
    return math.ceil(3.0 / target_rate)


def percentile(values: Iterable[float], pct: float) -> float | None:
    data = sorted(values)
    if not data:
        return None
    rank = max(0, math.ceil(pct / 100.0 * len(data)) - 1)
    return data[rank]


def completeness_claim(slices_ok: int, slices_required: int) -> bool:
    """SS13.1 pagination completeness: only a fully retrieved set may back a "complete results" statement."""
    return slices_required > 0 and slices_ok >= slices_required


def evidence_sufficiency(sample: dict[str, Any] | None) -> dict[str, Any]:
    """What the recorded sample supports. Statistical adequacy is required for SCOPED GA only (SS15.1)."""
    s = sample or {}
    records = int(s.get("records_reviewed") or 0)
    days = int(s.get("days_observed") or 0)
    submarkets = int(s.get("submarkets") or 0)
    population = s.get("full_population_size")
    full_population = isinstance(population, int) and 0 < population <= records
    sample_ok = full_population or (records >= MIN_SAMPLE_RECORDS and days >= MIN_SAMPLE_DAYS and submarkets >= MIN_SUBMARKETS)
    confirmed = int(s.get("confirmed_availability_observations") or 0)
    contradicted = int(s.get("false_available_count") or 0)
    availability_ok = contradicted == 0 and confirmed >= observations_needed(FALSE_AVAILABLE_TARGET)
    precision = room_precision(int(s.get("validated_rooms") or 0), int(s.get("auto_labelled_rooms") or 0))
    return {
        "sample_ok": bool(sample_ok), "narrow_pilot_only": bool(full_population and records < MIN_SAMPLE_RECORDS),
        "availability_statistically_supported": bool(availability_ok),
        "room_precision": precision, "room_precision_ok": precision is not None and precision >= ROOM_PRECISION_TARGET,
    }


def weighted_score(dimension_scores: dict[str, Any] | None) -> int | None:
    """0-100 from the six dimensions, each given 0-100. None when any dimension is missing."""
    if not dimension_scores:
        return None
    total = 0.0
    for key, weight in WEIGHTS.items():
        value = dimension_scores.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
            return None
        total += weight * value / 100.0
    return int(round(total))


def manifest_hash(rows: Iterable[Any]) -> str:
    items = sorted((str(_get(r, "code")), str(_get(r, "content_hash"))) for r in rows)
    return hashlib.sha256("|".join(f"{c}:{h}" for c, h in items).encode()).hexdigest()


# -- assessment ----------------------------------------------------------------------------------

@dataclass
class Assessment:
    failing_gates: list[str]
    score: int | None
    sufficiency: dict[str, Any]
    missing_evidence: list[str]
    supported_decision: str
    reasons: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {"failing_gates": self.failing_gates, "score": self.score, "sufficiency": self.sufficiency,
                "missing_evidence": self.missing_evidence, "supported_decision": self.supported_decision,
                "reasons": self.reasons}


def assess(cert: Any, evidence_codes: Sequence[str] = ()) -> Assessment:
    """The strongest decision the recorded evidence supports. It never exceeds what the hard gates allow."""
    failed = failing_gates(cert, ignore=("G09",))  # G09 is the executive decision this assessment informs
    score = weighted_score(_get(cert, "dimension_scores"))
    suff = evidence_sufficiency(_get(cert, "sample_counts"))
    have = set(evidence_codes)
    reasons: list[str] = []
    gaps = rights_gaps(cert)
    if gaps:
        reasons.append("RIGHTS_MATRIX_INCOMPLETE:" + ",".join(gaps))

    if failed:
        # SS3: a score never compensates for a failing safety gate. Gates that are merely UNKNOWN keep the
        # provider internal; a FAIL is a NO-GO.
        gates = normalise_gates(_get(cert, "gate_results"))
        decision = NO_GO if any(gates[g] == GATE_FAIL for g in failed) else INTERNAL_PILOT_GO
        reasons.append("GATES:" + ",".join(failed))
    elif score is None:
        decision = INTERNAL_PILOT_GO
        reasons.append("SCORE_MISSING")
    elif score < RESTRICTED_SCORE:
        decision = INTERNAL_PILOT_GO
        reasons.append(f"SCORE_BELOW_{RESTRICTED_SCORE}")
    else:
        decision = SCOPED_GA_GO if score >= GA_SCORE else RESTRICTED_GO
        if score < GA_SCORE:
            reasons.append("SCORE_RESTRICTED_BAND")
        if decision == SCOPED_GA_GO and not (suff["sample_ok"] and suff["availability_statistically_supported"]
                                            and suff["room_precision_ok"]):
            decision = RESTRICTED_GO  # honest labels, narrow scope; the numerical target is not established
            reasons.append("STATISTICAL_EVIDENCE_INADEQUATE_FOR_GA")
        if gaps and decision == SCOPED_GA_GO:
            decision = RESTRICTED_GO

    missing: list[str] = []
    if decision == SCOPED_GA_GO:
        missing = [c for c in GA_EVIDENCE if c not in have]
        if missing:
            decision = RESTRICTED_GO
            reasons.append("EVIDENCE_MANIFEST_INCOMPLETE_FOR_GA")
    if decision == RESTRICTED_GO:
        missing = [c for c in RESTRICTED_EVIDENCE if c not in have]
        if missing:
            decision = INTERNAL_PILOT_GO
            reasons.append("EVIDENCE_MANIFEST_INCOMPLETE")
    return Assessment(failed, score, suff, missing, decision, reasons)


# -- persistence ---------------------------------------------------------------------------------

def get_certification(db: Session, certification_id: int) -> ProviderCertification:
    cert = db.get(ProviderCertification, certification_id)
    if cert is None:
        raise CertificationError("CERTIFICATION_NOT_FOUND")
    return cert


def _check_version(cert: ProviderCertification, expected: int | None) -> None:
    if expected is not None and expected != cert.version:
        raise CertificationError("VERSION_CONFLICT", f"have {cert.version}")


def _bump(cert: ProviderCertification) -> None:
    cert.version = (cert.version or 1) + 1
    certifications.invalidate()  # a change must reach the request path now, not after the snapshot TTL


def create_certification(db: Session, *, provider_id: str, feed_id: str, market_code: str, actor: str,
                         **fields: Any) -> ProviderCertification:
    """Open a certification in PROSPECT. G00 (scope) needs the exact tuple, so the essentials are mandatory."""
    if not provider_id or not feed_id or not market_code:
        raise CertificationError("SCOPE_INCOMPLETE", "provider, feed and market are required")
    allowed = {"legal_entity_id", "api_version", "geographic_scope", "capability_scope", "permitted_unit_types",
               "allowed_purposes", "allowed_channels", "display_surfaces", "contract_version", "environment",
               "rights_version"}
    extra = set(fields) - allowed
    if extra:
        raise CertificationError("UNKNOWN_FIELDS", ",".join(sorted(extra)))
    values: dict[str, Any] = dict(
        geographic_scope=[], capability_scope=[], permitted_unit_types=[], allowed_purposes=[], allowed_channels=[],
        display_surfaces=[], contract_version="", environment="PRODUCTION",
    )
    values.update({k: v for k, v in fields.items() if v is not None})
    values["environment"] = str(values["environment"]).upper()
    cert = ProviderCertification(
        provider_id=provider_id, feed_id=feed_id, market_code=market_code.upper(), lifecycle_state=PROSPECT,
        rights_matrix={}, gate_results={g: GATE_UNKNOWN for g in GATES}, dimension_scores={}, sample_counts={},
        approved_scope=[], cycle=1, version=1, **values,
    )
    db.add(cert)
    db.flush()
    _audit(db, "created", cert, f"provider={provider_id};market={cert.market_code};by={actor}")
    return cert


def set_rights_matrix(db: Session, cert: ProviderCertification, matrix: dict[str, Any], *, rights_version: str,
                      actor: str, expected_version: int | None = None) -> ProviderCertification:
    _check_version(cert, expected_version)
    if cert.lifecycle_state in TERMINAL_STATES:
        raise CertificationError("CERTIFICATION_CLOSED")
    clean: dict[str, Any] = {}
    for cap, entry in matrix.items():
        if cap not in CAPABILITIES:
            raise CertificationError("UNKNOWN_CAPABILITY", cap)
        if not isinstance(entry, dict) or entry.get("allowed") not in (True, False, None):
            raise CertificationError("RIGHT_ENTRY_INVALID", cap)
        clean[cap] = {"allowed": entry.get("allowed"), "contract_text": str(entry.get("contract_text") or "")[:4000],
                      "counsel_interpretation": str(entry.get("counsel_interpretation") or "")[:4000]}
    if cert.rights_version and cert.rights_version != rights_version:
        _void_decision(cert, "RIGHTS_CHANGED")  # SS2.2: a rights change means reassessment
    cert.rights_matrix, cert.rights_version = clean, rights_version
    _bump(cert)
    _audit(db, "rights_set", cert, f"version={rights_version};by={actor}")
    return cert


def set_gate(db: Session, cert: ProviderCertification, gate: str, result: str, *, actor: str,
             reference: str, expected_version: int | None = None) -> ProviderCertification:
    _check_version(cert, expected_version)
    if gate not in GATES:
        raise CertificationError("UNKNOWN_GATE", gate)
    result = result.upper()
    if result not in (GATE_PASS, GATE_FAIL, GATE_UNKNOWN, GATE_NA):
        raise CertificationError("GATE_RESULT_INVALID", result)
    if result == GATE_NA and gate in NEVER_NA:
        raise CertificationError("GATE_NOT_OPTIONAL", gate)
    if not reference:
        raise CertificationError("GATE_REFERENCE_REQUIRED")  # a result with no evidence pointer is not recorded
    gates = normalise_gates(cert.gate_results)
    gates[gate] = result
    cert.gate_results = gates
    if result != GATE_PASS and cert.lifecycle_state in ENABLING_STATES:
        cert.lifecycle_state, cert.suspended_from = DEGRADED, cert.lifecycle_state  # a gate that stops passing degrades it
    _bump(cert)
    _audit(db, "gate_set", cert, f"{gate}={result};ref={reference[:120]};by={actor}")
    return cert


def set_metrics(db: Session, cert: ProviderCertification, *, dimension_scores: dict[str, Any] | None,
                sample_counts: dict[str, Any] | None, window_start: datetime | None, window_end: datetime | None,
                actor: str) -> ProviderCertification:
    if dimension_scores is not None:
        if set(dimension_scores) - set(WEIGHTS):
            raise CertificationError("UNKNOWN_DIMENSION")
        cert.dimension_scores = dict(dimension_scores)
    if sample_counts is not None:
        cert.sample_counts = dict(sample_counts)
    cert.metrics_window_start, cert.metrics_window_end = window_start, window_end
    cert.score_0_to_100 = weighted_score(cert.dimension_scores)
    _bump(cert)
    _audit(db, "metrics_set", cert, f"score={cert.score_0_to_100};by={actor}")
    return cert


def _current_evidence(db: Session, cert: ProviderCertification) -> list[CertificationEvidence]:
    """Latest row per code for the current cycle."""
    latest: dict[str, CertificationEvidence] = {}
    rows = (db.query(CertificationEvidence).filter_by(certification_id=cert.id, cycle=cert.cycle)
            .order_by(CertificationEvidence.id).all())
    for row in rows:
        latest[row.code] = row
    return list(latest.values())


def record_evidence(db: Session, cert: ProviderCertification, *, code: str, artifact_ref: str, content: str | bytes,
                    actor: str) -> CertificationEvidence:
    if code not in EVIDENCE_CODES:
        raise CertificationError("UNKNOWN_EVIDENCE_CODE", code)
    if not artifact_ref:
        raise CertificationError("ARTIFACT_REF_REQUIRED")
    data = content.encode() if isinstance(content, str) else content
    row = CertificationEvidence(
        certification_id=cert.id, cycle=cert.cycle, code=code, owner_role=EVIDENCE_OWNER[code],
        artifact_ref=artifact_ref[:500], content_hash=hashlib.sha256(data).hexdigest(), recorded_by=actor[:120],
    )
    db.add(row)
    db.flush()
    cert.evidence_manifest_hash = manifest_hash(_current_evidence(db, cert))
    _bump(cert)
    _audit(db, "evidence", cert, f"{code};by={actor}")
    return row


def sign(db: Session, cert: ProviderCertification, *, role: str, signer_ref: str, decision: str, reference: str,
         now: datetime | None = None) -> CertificationSignoff:
    """One signature per role per cycle, bound to the current manifest hash. No signer may hold two roles."""
    if role not in SIGNER_ROLES:
        raise CertificationError("UNKNOWN_ROLE", role)
    decision = decision.upper()
    if decision not in ("APPROVE", "REJECT"):
        raise CertificationError("DECISION_INVALID")
    if not signer_ref or not reference:
        raise CertificationError("SIGNATURE_INCOMPLETE")
    if cert.lifecycle_state in TERMINAL_STATES or cert.lifecycle_state == SUSPENDED:
        raise CertificationError("CERTIFICATION_CLOSED")
    others = db.query(CertificationSignoff).filter(
        CertificationSignoff.certification_id == cert.id, CertificationSignoff.cycle == cert.cycle,
        CertificationSignoff.role != role,
    ).all()
    if any(o.signer_ref == signer_ref for o in others):
        raise CertificationError("SEPARATION_OF_DUTIES", "one person cannot sign for two functions")  # SS2.3
    if db.query(CertificationSignoff).filter_by(certification_id=cert.id, cycle=cert.cycle, role=role).first():
        raise CertificationError("ALREADY_SIGNED", role)
    row = CertificationSignoff(certification_id=cert.id, cycle=cert.cycle, role=role, signer_ref=signer_ref[:120],
                               decision=decision, reference=reference[:200], manifest_hash=cert.evidence_manifest_hash,
                               signed_at=now or _now())
    db.add(row)
    db.flush()
    _audit(db, "signed", cert, f"role={role};decision={decision}")
    return row


def valid_signoffs(db: Session, cert: ProviderCertification) -> dict[str, CertificationSignoff]:
    """Approvals still valid: current cycle, given against the current manifest."""
    rows = db.query(CertificationSignoff).filter_by(certification_id=cert.id, cycle=cert.cycle).all()
    return {r.role: r for r in rows if r.decision == "APPROVE" and r.manifest_hash == cert.evidence_manifest_hash}


def _void_decision(cert: ProviderCertification, why: str) -> None:
    """A material change after approval: the approval no longer stands (SS2.2 reassessment)."""
    if cert.lifecycle_state in ENABLING_STATES:
        cert.suspended_from, cert.lifecycle_state = cert.lifecycle_state, DEGRADED
        cert.suspension_reason = why[:200]
    cert.decision_class = None


def decide(db: Session, cert: ProviderCertification, *, decision: str, approved_scope: Sequence[str], decided_by: str,
           expires_at: datetime, conditions: str | None = None, now: datetime | None = None) -> ProviderCertification:
    """The Global CTO's written decision (G09). It can never exceed what the evidence and signatures support."""
    now = now or _now()
    if decision not in DECISIONS:
        raise CertificationError("DECISION_INVALID")
    if cert.lifecycle_state in TERMINAL_STATES or cert.lifecycle_state == SUSPENDED:
        raise CertificationError("CERTIFICATION_CLOSED")
    if decision == NO_GO:
        cert.decision_class, cert.decision_by, cert.decision_at, cert.approved_scope = NO_GO, decided_by, now, []
        _set_gate_direct(cert, "G09", GATE_FAIL)
        _audit(db, "decided", cert, f"{NO_GO};by={decided_by}")
        _bump(cert)
        return cert
    if _aware(expires_at) is None or _aware(expires_at) <= now:
        raise CertificationError("EXPIRY_REQUIRED", "a release decision carries a future expiry")
    unknown = [c for c in approved_scope if c not in CAPABILITIES]
    if unknown:
        raise CertificationError("UNKNOWN_CAPABILITY", ",".join(unknown))
    not_licensed = [c for c in approved_scope if not right_allowed(cert, c)]
    if decision != INTERNAL_PILOT_GO and not_licensed:
        raise CertificationError("RIGHT_NOT_GRANTED", ",".join(not_licensed))  # default DENY beyond the licence
    if decision == RESTRICTED_GO and not conditions:
        raise CertificationError("CONDITIONS_REQUIRED", "a restricted release states its scope and audience")

    evidence = _current_evidence(db, cert)
    a = assess(cert, [e.code for e in evidence])
    if _RANK[decision] > _RANK[a.supported_decision]:
        raise CertificationError("EVIDENCE_DOES_NOT_SUPPORT", f"supported={a.supported_decision};" + ";".join(a.reasons))
    if decision in (RESTRICTED_GO, SCOPED_GA_GO):
        signed = valid_signoffs(db, cert)
        absent = [r for r in SIGNER_ROLES if r not in signed]
        if absent:
            raise CertificationError("SIGNATURES_MISSING", ",".join(absent))
        _set_gate_direct(cert, "G09", GATE_PASS)
        a = assess(cert, [e.code for e in evidence])
    cert.decision_class, cert.decision_by, cert.decision_at = decision, decided_by, now
    cert.approved_scope, cert.restricted_release_conditions = list(approved_scope), conditions
    cert.valid_from, cert.expires_at, cert.last_reviewed_at = now, _aware(expires_at), now
    cert.score_0_to_100 = a.score
    cert.lifecycle_state = {SCOPED_GA_GO: CERTIFIED, RESTRICTED_GO: PILOT_RESTRICTED,
                            INTERNAL_PILOT_GO: PILOT_INTERNAL}[decision]
    cert.suspended_from = cert.suspension_reason = None
    _bump(cert)
    _audit(db, "decided", cert, f"{decision};scope={','.join(approved_scope)};by={decided_by}")
    return cert


def _set_gate_direct(cert: ProviderCertification, gate: str, result: str) -> None:
    gates = normalise_gates(cert.gate_results)
    gates[gate] = result
    cert.gate_results = gates


def transition(db: Session, cert: ProviderCertification, to_state: str, *, actor: str,
               expected_version: int | None = None) -> ProviderCertification:
    """A manual lifecycle move. CERTIFIED / PILOT_RESTRICTED are reachable only through ``decide``."""
    _check_version(cert, expected_version)
    if to_state not in STATES:
        raise CertificationError("UNKNOWN_STATE", to_state)
    if to_state in (CERTIFIED, PILOT_RESTRICTED) and cert.lifecycle_state in (PROSPECT, DUE_DILIGENCE, SANDBOX_VALIDATED, PILOT_INTERNAL):
        raise CertificationError("DECISION_REQUIRED", "use the signed release decision")
    if to_state in (CERTIFIED, PILOT_RESTRICTED) and cert.lifecycle_state == DEGRADED:
        raise CertificationError("DECISION_REQUIRED", "a degraded provider is re-approved, not flipped back")
    if to_state not in TRANSITIONS.get(cert.lifecycle_state, ()):
        raise CertificationError("TRANSITION_NOT_ALLOWED", f"{cert.lifecycle_state}->{to_state}")
    cert.lifecycle_state = to_state
    _bump(cert)
    _audit(db, "transition", cert, f"->{to_state};by={actor}")
    return cert


def suspend(db: Session, cert: ProviderCertification, *, reason: str, actor: str, trigger: str | None = None,
            revoke: bool = False, now: datetime | None = None) -> ProviderCertification:
    """Immediate: quarantine the provider, stop its use, never wait for a review (SS2.2, SS15.3).

    The source's kill switch is thrown so search, display, outreach and cache all stop through the existing
    licence check, which is the same path every call already takes.
    """
    now = now or _now()
    if cert.lifecycle_state not in (SUSPENDED, REVOKED, RETIRED):
        cert.suspended_from = cert.lifecycle_state
    if cert.lifecycle_state != REVOKED:
        cert.lifecycle_state = REVOKED if revoke else SUSPENDED
    cert.suspension_reason = f"{trigger + ': ' if trigger else ''}{reason}"[:200]
    cert.decision_class = None
    cert.approved_scope = []
    if revoke:
        cert.revoked_at = now
    kill_source(db, cert.provider_id, now=now)
    _bump(cert)
    _audit(db, "suspended" if not revoke else "revoked", cert, f"{trigger or 'MANUAL'};{reason};by={actor}")
    return cert


def kill_source(db: Session, source_id: str, *, now: datetime | None = None) -> bool:
    """Throw the registry kill switch for the source (the existing licence check then blocks every purpose)."""
    row = db.query(SourceRightRegistry).filter_by(source_id=source_id).first()
    if row is None:
        return False
    row.kill_switch = True
    db.flush()
    try:
        from app.services.source_rights_registry import registry

        registry.invalidate()
    except Exception:  # noqa: BLE001
        pass
    return True


def apply_trigger(db: Session, provider_id: str, trigger: str, *, detail: str = "", actor: str = "system") -> int:
    """SS15.3 automatic review: suspend every enabling certification of the provider. Returns how many."""
    if trigger not in IMMEDIATE_TRIGGERS:
        raise CertificationError("UNKNOWN_TRIGGER", trigger)
    count = 0
    rows = db.query(ProviderCertification).filter(
        ProviderCertification.provider_id == provider_id,
        ProviderCertification.lifecycle_state.notin_(TERMINAL_STATES + (SUSPENDED,)),
    ).all()
    for cert in rows:
        suspend(db, cert, reason=detail or trigger, actor=actor, trigger=trigger)
        count += 1
    if not rows:
        kill_source(db, provider_id)  # a source with no certification at all is still stopped
    return count


def recertify(db: Session, cert: ProviderCertification, *, regression_pack_ref: str, legal_evidence_ref: str,
              trust_evidence_ref: str, actor: str) -> ProviderCertification:
    """Reinstatement is never automatic (SS15.3, C45). It needs the regression pack, renewed legal and trust
    evidence, and then starts a fresh cycle: signatures, evidence and gates of the old cycle no longer count.
    It returns the provider to internal pilot; a new signed decision is what enables anything again."""
    if cert.lifecycle_state == REVOKED or cert.lifecycle_state == RETIRED:
        raise CertificationError("CERTIFICATION_CLOSED", "a revoked or retired certification is not reinstated")
    if not (regression_pack_ref and legal_evidence_ref and trust_evidence_ref):
        raise CertificationError("RECERTIFICATION_EVIDENCE_REQUIRED")
    cert.cycle = (cert.cycle or 1) + 1
    cert.lifecycle_state = PILOT_INTERNAL
    cert.gate_results = {g: GATE_UNKNOWN for g in GATES}
    cert.approved_scope, cert.decision_class, cert.decision_by, cert.decision_at = [], None, None, None
    cert.expires_at = cert.valid_from = cert.revoked_at = None
    cert.evidence_manifest_hash = None
    cert.suspended_from = cert.suspension_reason = None
    _bump(cert)
    _audit(db, "recertify", cert,
           f"cycle={cert.cycle};regression={regression_pack_ref[:80]};legal={legal_evidence_ref[:80]};trust={trust_evidence_ref[:80]};by={actor}")
    return cert


def expire_due(db: Session, now: datetime | None = None) -> int:
    """Scheduled sweep: an enabling certification past its expiry is suspended, never left running (SS15.1)."""
    now = now or _now()
    count = 0
    for cert in db.query(ProviderCertification).filter(ProviderCertification.lifecycle_state.in_(ENABLING_STATES)).all():
        end = _aware(cert.expires_at)
        if end is None or end <= now:
            suspend(db, cert, reason="certification expired", actor="system", trigger="LICENSE_EXPIRED", now=now)
            count += 1
    return count


def sweep_licences(db: Session, now: datetime | None = None) -> int:
    """A source whose licence has expired has every enabling certification suspended (C08, RB-03)."""
    now = now or _now()
    count = 0
    expired = [r.source_id for r in db.query(SourceRightRegistry).all()
               if _aware(r.licence_expires_at) is not None and _aware(r.licence_expires_at) <= now]
    for source_id in expired:
        live = db.query(ProviderCertification).filter(
            ProviderCertification.provider_id == source_id,
            ProviderCertification.lifecycle_state.in_(ENABLING_STATES + (DEGRADED,)),
        ).count()
        if live:
            count += apply_trigger(db, source_id, "LICENSE_EXPIRED", detail="source licence expired", actor="system")
    return count


# -- lookups used by the website gate ------------------------------------------------------------

def certification_for(db: Session, provider_id: str, market: str, environment: str | None = None) -> ProviderCertification | None:
    """The newest certification of this provider and market, preferring one that is currently enabling."""
    rows = (db.query(ProviderCertification)
            .filter(ProviderCertification.provider_id == provider_id,
                    ProviderCertification.market_code == (market or "").upper())
            .order_by(ProviderCertification.id.desc()).all())
    for row in rows:
        if row.lifecycle_state in ENABLING_STATES:
            return row
    return rows[0] if rows else None


_SNAPSHOT_FIELDS = ("id", "provider_id", "market_code", "lifecycle_state", "approved_scope", "rights_matrix", "gate_results",
                    "valid_from", "expires_at", "revoked_at", "environment")
SNAPSHOT_TTL_SECONDS = 30


class CertificationRegistry:
    """Read-through snapshot of certifications for the request path, like the source rights registry: a short
    TTL so a suspension takes effect within seconds, and a database failure means NO certification (deny)."""

    def __init__(self) -> None:
        self._rows: dict[str, list[dict[str, Any]]] | None = None
        self._loaded_at = 0.0

    @property
    def _cache(self) -> dict[str, list[dict[str, Any]]] | None:
        return self._rows

    @_cache.setter
    def _cache(self, rows: dict[str, list[dict[str, Any]]] | None) -> None:
        self._rows = rows
        self._loaded_at = time.monotonic()

    def invalidate(self) -> None:
        self._rows = None

    def _load(self) -> dict[str, list[dict[str, Any]]]:
        if self._rows is not None and time.monotonic() - self._loaded_at < SNAPSHOT_TTL_SECONDS:
            return self._rows
        rows: dict[str, list[dict[str, Any]]] = {}
        try:
            from app.db.session import SessionLocal

            with SessionLocal() as db:
                for cert in db.query(ProviderCertification).all():
                    rows.setdefault(cert.provider_id, []).append({k: getattr(cert, k) for k in _SNAPSHOT_FIELDS})
        except Exception:  # noqa: BLE001 - unreadable means nothing is certified
            rows = {}
        self._cache = rows
        return rows

    def blockers(self, source_id: str, markets: Sequence[str], capabilities: Sequence[str] = ("DISCOVER", "DISPLAY"),
                 now: datetime | None = None) -> list[str]:
        """Empty list = every capability is enabled for at least one of ``markets``. Otherwise why not."""
        certs = self._load().get(source_id, [])
        if not certs:
            return ["NO_CERTIFICATION"]
        best: list[str] | None = None
        for market in markets or ("",):
            found: list[str] = []
            for cap in capabilities:
                matching = [c for c in certs if str(c.get("market_code") or "").upper() == str(market or "").upper()]
                if not matching:
                    found.append("NO_CERTIFICATION_FOR_MARKET")
                    break
                found.extend(min((evaluate_enable(c, cap, market, now, flags_on=None) for c in matching), key=len))
            if not found:
                return []
            best = found if best is None or len(found) < len(best) else best
        return best or ["NO_CERTIFICATION"]


certifications = CertificationRegistry()


def health_summary(db: Session) -> list[dict[str, Any]]:
    """Read-only list for the operations view: one line per certification and why it is not enabling."""
    now = _now()
    out = []
    for cert in db.query(ProviderCertification).order_by(ProviderCertification.id).all():
        out.append({
            "id": cert.id, "provider_id": cert.provider_id, "feed_id": cert.feed_id, "market": cert.market_code,
            "state": cert.lifecycle_state, "decision": cert.decision_class, "score": cert.score_0_to_100,
            "failing_gates": failing_gates(cert), "expires_at": cert.expires_at,
            "blockers": evaluate_enable(cert, "DISPLAY", cert.market_code, now, flags_on=None),
        })
    return out
