"""ZR-EXT-GATE-003 (Document 03): provider certification, hard gates and the release decision.

Case ids (C01-C45) refer to the document's acceptance register; a test names the cases it covers.
Cases that exercise Document 01/02 controls are tested in test_external_dq_controls.py and
test_external_oc_controls*.py (see docs/ZR-EXT-GATE-003-register.md for the case-by-case map).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models.external_certification import CertificationReceipt, ProviderCertification
from app.models.external_search import ExternalObservation, SourceEventReceipt, SourceRightRegistry
from app.services import provider_certification as pc
from app.services.certification_metrics import sample_report, suppression_report
from app.services.external_provenance import (
    PROD_ELIGIBLE, SANDBOX_ONLY, check_schema_drift, classify, contains_secret, may_reach_controlled_ui,
    schema_fingerprint, source_environment,
)
from app.services.source_rights_registry import registry

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
FUTURE = NOW + timedelta(days=90)
ALL_GATES = {g: "PASS" for g in pc.GATES}


def _rights(allowed=("DISCOVER", "DISPLAY", "CACHE")):
    return {cap: {"allowed": cap in allowed, "contract_text": "clause 4.1", "counsel_interpretation": "ok"}
            for cap in pc.CAPABILITIES}


def _cert_dict(**kw):
    base = dict(id=1, provider_id="rentcast", market_code="US", lifecycle_state=pc.CERTIFIED, environment="PRODUCTION",
                approved_scope=["DISCOVER", "DISPLAY"], rights_matrix=_rights(), gate_results=dict(ALL_GATES),
                valid_from=NOW - timedelta(days=1), expires_at=FUTURE, revoked_at=None)
    base.update(kw)
    return base


def _blockers(cert, cap="DISPLAY", market="US", **kw):
    kw.setdefault("flags_on", True)
    return pc.evaluate_enable(cert, cap, market, NOW, **kw)


def _db_cert(db, **kw):
    fields = dict(provider_id="rentcast", feed_id="rentcast-rentals", market_code="US", contract_version="v1")
    fields.update(kw)
    cert = pc.create_certification(db, actor="eng", **fields)
    pc.set_rights_matrix(db, cert, _rights(), rights_version="R1", actor="legal")
    for g in pc.GATES[:-1]:
        pc.set_gate(db, cert, g, "PASS", actor="qa", reference=f"E-{g}")
    pc.set_metrics(db, cert, dimension_scores={k: 95 for k in pc.WEIGHTS}, window_start=NOW - timedelta(days=20),
                   window_end=NOW, actor="qa", sample_counts={
                       "records_reviewed": 250, "days_observed": 20, "submarkets": 3, "validated_rooms": 99,
                       "auto_labelled_rooms": 100, "confirmed_availability_observations": 700, "false_available_count": 0})
    return cert


def _evidence_and_signatures(db, cert, codes=pc.EVIDENCE_CODES):
    for code in codes:
        pc.record_evidence(db, cert, code=code, artifact_ref=f"vault://{code}", content=f"proof {code}", actor="eng")
    for i, role in enumerate(pc.SIGNER_ROLES):
        pc.sign(db, cert, role=role, signer_ref=f"person-{i}", decision="APPROVE", reference=f"sig-{role}")


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    registry._cache = None
    pc.certifications._cache = None
    monkeypatch.setattr(settings, "external_require_certification", False)
    yield
    registry._cache = None
    pc.certifications._cache = None


# -- activation rule (SS19.3): C01, C02, C04, C05-C09, C45 -------------------------------------------

def test_fully_certified_scope_is_enabled():
    assert _blockers(_cert_dict()) == []


def test_no_certification_object_stops_everything():  # G00
    assert pc.evaluate_enable(None, "DISPLAY", "US", NOW) == ["NO_CERTIFICATION"]


def test_feed_enabled_for_wrong_country_is_denied_before_query():  # C01
    assert "MARKET_MISMATCH" in _blockers(_cert_dict(), market="GB")


def test_unknown_new_capability_is_denied_pending_a_licence():  # C02
    assert "UNKNOWN_CAPABILITY" in _blockers(_cert_dict(), cap="TELEPORT")
    assert "CAPABILITY_NOT_APPROVED" in _blockers(_cert_dict(), cap="CONTACT")


@pytest.mark.parametrize("cap", ["CACHE", "DISPLAY_MEDIA", "CONTACT", "NEGOTIATE", "ENRICH", "SHARE", "DERIVE", "RETAIN"])
def test_a_right_that_is_absent_or_false_is_deny(cap):  # C05, C06, C07, C09 and the rest of SS4.2
    cert = _cert_dict(approved_scope=[cap], rights_matrix={})
    assert "RIGHT_NOT_GRANTED" in _blockers(cert, cap=cap)
    cert = _cert_dict(approved_scope=[cap], rights_matrix={cap: {"allowed": None}})
    assert "RIGHT_NOT_GRANTED" in _blockers(cert, cap=cap)  # unknown is DENY
    cert = _cert_dict(approved_scope=[cap], rights_matrix={cap: {"allowed": False}})
    assert "RIGHT_NOT_GRANTED" in _blockers(cert, cap=cap)


def test_display_not_licensed_but_fetch_allowed_stays_internal():  # C05
    cert = _cert_dict(rights_matrix=_rights(allowed=("DISCOVER",)), approved_scope=["DISCOVER", "DISPLAY"])
    assert _blockers(cert, cap="DISCOVER") == []
    assert "RIGHT_NOT_GRANTED" in _blockers(cert, cap="DISPLAY")


def test_licence_absent_or_expired_blocks():  # C04, C08
    assert "STATE_PROSPECT" in _blockers(_cert_dict(lifecycle_state=pc.PROSPECT))
    assert "EXPIRED" in _blockers(_cert_dict(expires_at=NOW - timedelta(seconds=1)))
    assert "NO_EXPIRY" in _blockers(_cert_dict(expires_at=None))
    assert "NOT_EFFECTIVE" in _blockers(_cert_dict(valid_from=NOW + timedelta(days=1)))


@pytest.mark.parametrize("state", [pc.PROSPECT, pc.DUE_DILIGENCE, pc.SANDBOX_VALIDATED, pc.PILOT_INTERNAL, pc.DEGRADED,
                                   pc.SUSPENDED, pc.REVOKED, pc.RETIRED])
def test_only_certified_or_restricted_pilot_enable(state):
    assert f"STATE_{state}" in _blockers(_cert_dict(lifecycle_state=state))
    assert _blockers(_cert_dict(lifecycle_state=pc.PILOT_RESTRICTED)) == []


def test_unknown_or_failed_gate_blocks_and_a_score_never_compensates():  # SS3 gate logic
    gates = dict(ALL_GATES, G04="UNKNOWN")
    assert any(b.startswith("GATES_NOT_PASSED:G04") for b in _blockers(_cert_dict(gate_results=gates)))
    gates = dict(ALL_GATES, G06="FAIL")
    cert = _cert_dict(gate_results=gates, dimension_scores={k: 100 for k in pc.WEIGHTS})
    assert any("G06" in b for b in _blockers(cert))
    assert pc.assess(cert).supported_decision == pc.NO_GO


def test_not_applicable_is_refused_for_the_core_gates():
    gates = pc.normalise_gates({"G01": "NOT_APPLICABLE", "G05": "NOT_APPLICABLE"})
    assert gates["G01"] == "UNKNOWN" and gates["G05"] == "NOT_APPLICABLE"


def test_flag_off_quarantine_policy_and_environment_block():
    assert "FLAG_OFF" in _blockers(_cert_dict(), flags_on=False)
    assert "QUARANTINED" in _blockers(_cert_dict(), quarantined=True)
    assert "POLICY_DENIED" in _blockers(_cert_dict(), policy_allow=False)
    assert "ENVIRONMENT_MISMATCH" in _blockers(_cert_dict(environment="SANDBOX"))  # sandbox cert never enables


def test_fee_sharing_stays_off_without_the_switch():  # C36
    cert = _cert_dict(approved_scope=["NEGOTIATE"], rights_matrix=_rights(allowed=("NEGOTIATE",)))
    assert "FEE_SHARING_DISABLED" in _blockers(cert, cap="NEGOTIATE")


# -- assessment, score, statistics (SS6, SS7.2, SS13) ---------------------------------------------------

def test_rule_of_three_needs_about_600_observations():
    assert pc.observations_needed(0.005) == 600
    assert pc.zero_failure_upper_bound(600) == pytest.approx(0.005)
    assert pc.zero_failure_upper_bound(0) is None


def test_score_bands_and_missing_dimension():
    assert pc.weighted_score({k: 100 for k in pc.WEIGHTS}) == 100
    assert pc.weighted_score({k: 90 for k in pc.WEIGHTS}) == 90
    assert pc.weighted_score({k: 90 for k in list(pc.WEIGHTS)[:-1]}) is None
    assert pc.weighted_score({**{k: 90 for k in pc.WEIGHTS}, "contract": 120}) is None


def _assess(score, **kw):
    cert = _cert_dict(dimension_scores={k: score for k in pc.WEIGHTS}, gate_results=dict(ALL_GATES, G09="UNKNOWN"),
                      sample_counts={"records_reviewed": 250, "days_observed": 20, "submarkets": 3, "validated_rooms": 99,
                                     "auto_labelled_rooms": 100, "confirmed_availability_observations": 700,
                                     "false_available_count": 0}, **kw)
    return pc.assess(cert, pc.EVIDENCE_CODES)


def test_disposition_thresholds():
    assert _assess(95).supported_decision == pc.SCOPED_GA_GO
    assert _assess(80).supported_decision == pc.RESTRICTED_GO
    assert _assess(60).supported_decision == pc.INTERNAL_PILOT_GO


def test_ga_needs_statistical_evidence_not_just_a_score():
    cert = _cert_dict(dimension_scores={k: 99 for k in pc.WEIGHTS}, gate_results=dict(ALL_GATES, G09="UNKNOWN"),
                      sample_counts={"records_reviewed": 40, "days_observed": 3, "submarkets": 1})
    a = pc.assess(cert, pc.EVIDENCE_CODES)
    assert a.supported_decision == pc.RESTRICTED_GO and "STATISTICAL_EVIDENCE_INADEQUATE_FOR_GA" in a.reasons
    # a smaller full population supports only a narrow pilot, never a countrywide claim
    assert pc.evidence_sufficiency({"records_reviewed": 60, "full_population_size": 60})["narrow_pilot_only"] is True


def test_missing_evidence_lowers_the_decision():
    cert = _cert_dict(dimension_scores={k: 99 for k in pc.WEIGHTS}, gate_results=dict(ALL_GATES, G09="UNKNOWN"),
                      sample_counts={"records_reviewed": 250, "days_observed": 20, "submarkets": 3, "validated_rooms": 99,
                                     "auto_labelled_rooms": 100, "confirmed_availability_observations": 700})
    assert pc.assess(cert, ["E01", "E02", "E03", "E06", "E08", "E10", "E11"]).supported_decision == pc.RESTRICTED_GO
    assert pc.assess(cert, ["E01"]).supported_decision == pc.INTERNAL_PILOT_GO


def test_room_precision_below_target_blocks_ga():
    a = pc.evidence_sufficiency({"validated_rooms": 95, "auto_labelled_rooms": 100})
    assert a["room_precision_ok"] is False
    assert pc.evidence_sufficiency({})["room_precision"] is None


def test_metric_report_reports_none_without_data():
    report = sample_report({})
    assert report["false_available_rate"] is None and report["room_precision"] is None
    ok = sample_report({"validated_rooms": 99, "auto_labelled_rooms": 100, "confirmed_availability_observations": 700,
                        "audited_samples": 10, "production_proven_samples": 10})
    assert ok["room_precision_meets_target"] is True and ok["live_source_authenticity"] == 1.0
    assert ok["false_available_meets_objective"] is True
    assert sample_report({"confirmed_availability_observations": 50})["false_available_meets_objective"] is False


def test_pagination_completeness_claim():  # C32
    assert pc.completeness_claim(5, 5) is True
    assert pc.completeness_claim(3, 5) is False  # pages failed after partial success: no complete-results claim
    assert pc.completeness_claim(0, 0) is False


# -- lifecycle, evidence, signatures, decision (SS2, SS17) -------------------------------------------------

def test_full_lifecycle_to_scoped_ga(db_session):
    cert = _db_cert(db_session)
    _evidence_and_signatures(db_session, cert)
    pc.decide(db_session, cert, decision=pc.SCOPED_GA_GO, approved_scope=["DISCOVER", "DISPLAY"], decided_by="cto",
              expires_at=FUTURE)
    assert cert.lifecycle_state == pc.CERTIFIED and cert.decision_class == pc.SCOPED_GA_GO
    assert pc.can_enable(cert, "DISPLAY", "US", datetime.now(timezone.utc), flags_on=True)
    assert not pc.can_enable(cert, "CONTACT", "US", datetime.now(timezone.utc), flags_on=True)


def test_certified_is_not_reachable_by_a_manual_transition(db_session):
    cert = _db_cert(db_session)
    pc.transition(db_session, cert, pc.DUE_DILIGENCE, actor="eng")
    pc.transition(db_session, cert, pc.PILOT_INTERNAL, actor="eng")
    for target in (pc.CERTIFIED, pc.PILOT_RESTRICTED):
        with pytest.raises(pc.CertificationError) as e:
            pc.transition(db_session, cert, target, actor="eng")
        assert e.value.code == "DECISION_REQUIRED"
    with pytest.raises(pc.CertificationError):
        pc.transition(db_session, cert, pc.PROSPECT, actor="eng")


def test_one_person_cannot_sign_for_two_functions(db_session):  # SS2.3
    cert = _db_cert(db_session)
    pc.sign(db_session, cert, role="SECURITY", signer_ref="sam", decision="APPROVE", reference="s1")
    with pytest.raises(pc.CertificationError) as e:
        pc.sign(db_session, cert, role="QA", signer_ref="sam", decision="APPROVE", reference="s2")
    assert e.value.code == "SEPARATION_OF_DUTIES"
    with pytest.raises(pc.CertificationError) as e:
        pc.sign(db_session, cert, role="SECURITY", signer_ref="other", decision="APPROVE", reference="s3")
    assert e.value.code == "ALREADY_SIGNED"


def test_decision_needs_all_nine_signatures(db_session):
    cert = _db_cert(db_session)
    for code in pc.EVIDENCE_CODES:
        pc.record_evidence(db_session, cert, code=code, artifact_ref=f"v://{code}", content=code, actor="eng")
    for i, role in enumerate(pc.SIGNER_ROLES[:-1]):
        pc.sign(db_session, cert, role=role, signer_ref=f"p{i}", decision="APPROVE", reference="r")
    with pytest.raises(pc.CertificationError) as e:
        pc.decide(db_session, cert, decision=pc.SCOPED_GA_GO, approved_scope=["DISCOVER"], decided_by="cto", expires_at=FUTURE)
    assert e.value.code == "SIGNATURES_MISSING" and "GLOBAL_CTO" in str(e.value)


def test_new_evidence_after_signing_voids_the_signatures(db_session):
    cert = _db_cert(db_session)
    _evidence_and_signatures(db_session, cert)
    assert len(pc.valid_signoffs(db_session, cert)) == 9
    pc.record_evidence(db_session, cert, code="E04", artifact_ref="v://E04b", content="a newer sample", actor="qa")
    assert pc.valid_signoffs(db_session, cert) == {}


def test_a_reject_signature_does_not_count(db_session):
    cert = _db_cert(db_session)
    _evidence_and_signatures(db_session, cert)
    row = db_session.query(pc.CertificationSignoff).filter_by(role="SECURITY").one()
    row.decision = "REJECT"
    assert "SECURITY" not in pc.valid_signoffs(db_session, cert)


def test_decision_cannot_exceed_the_evidence(db_session):
    cert = _db_cert(db_session)
    pc.set_metrics(db_session, cert, dimension_scores={k: 80 for k in pc.WEIGHTS}, sample_counts=cert.sample_counts,
                   window_start=None, window_end=None, actor="qa")
    _evidence_and_signatures(db_session, cert)
    with pytest.raises(pc.CertificationError) as e:
        pc.decide(db_session, cert, decision=pc.SCOPED_GA_GO, approved_scope=["DISCOVER"], decided_by="cto", expires_at=FUTURE)
    assert e.value.code == "EVIDENCE_DOES_NOT_SUPPORT"
    pc.decide(db_session, cert, decision=pc.RESTRICTED_GO, approved_scope=["DISCOVER"], decided_by="cto",
              expires_at=FUTURE, conditions="US pilot, 200 viewers, labelled unverified")
    assert cert.lifecycle_state == pc.PILOT_RESTRICTED


def test_decision_cannot_approve_an_unlicensed_capability(db_session):
    cert = _db_cert(db_session)
    _evidence_and_signatures(db_session, cert)
    with pytest.raises(pc.CertificationError) as e:
        pc.decide(db_session, cert, decision=pc.SCOPED_GA_GO, approved_scope=["CONTACT"], decided_by="cto", expires_at=FUTURE)
    assert e.value.code == "RIGHT_NOT_GRANTED"


def test_a_decision_needs_an_expiry_and_a_restricted_one_needs_conditions(db_session):
    cert = _db_cert(db_session)
    _evidence_and_signatures(db_session, cert)
    with pytest.raises(pc.CertificationError) as e:
        pc.decide(db_session, cert, decision=pc.SCOPED_GA_GO, approved_scope=["DISCOVER"], decided_by="cto",
                  expires_at=datetime.now(timezone.utc) - timedelta(days=1))
    assert e.value.code == "EXPIRY_REQUIRED"
    with pytest.raises(pc.CertificationError) as e:
        pc.decide(db_session, cert, decision=pc.RESTRICTED_GO, approved_scope=["DISCOVER"], decided_by="cto", expires_at=FUTURE)
    assert e.value.code == "CONDITIONS_REQUIRED"


def test_no_go_is_always_available_and_enables_nothing(db_session):
    cert = _db_cert(db_session)
    pc.decide(db_session, cert, decision=pc.NO_GO, approved_scope=[], decided_by="cto", expires_at=None)
    assert cert.decision_class == pc.NO_GO and cert.approved_scope == []
    assert not pc.can_enable(cert, "DISCOVER", "US", datetime.now(timezone.utc), flags_on=True)


def test_rights_change_after_approval_degrades_it(db_session):  # SS2.2 reassessment
    cert = _db_cert(db_session)
    _evidence_and_signatures(db_session, cert)
    pc.decide(db_session, cert, decision=pc.SCOPED_GA_GO, approved_scope=["DISCOVER"], decided_by="cto", expires_at=FUTURE)
    pc.set_rights_matrix(db_session, cert, _rights(allowed=("DISCOVER",)), rights_version="R2", actor="legal")
    assert cert.lifecycle_state == pc.DEGRADED and cert.decision_class is None


def test_a_gate_that_stops_passing_degrades_a_live_certification(db_session):
    cert = _db_cert(db_session)
    _evidence_and_signatures(db_session, cert)
    pc.decide(db_session, cert, decision=pc.SCOPED_GA_GO, approved_scope=["DISCOVER"], decided_by="cto", expires_at=FUTURE)
    pc.set_gate(db_session, cert, "G05", "FAIL", actor="trust", reference="incident-9")
    assert cert.lifecycle_state == pc.DEGRADED
    with pytest.raises(pc.CertificationError) as e:
        pc.transition(db_session, cert, pc.CERTIFIED, actor="eng")
    assert e.value.code == "DECISION_REQUIRED"  # re-approved, never flipped back


def test_a_gate_result_needs_an_evidence_reference(db_session):
    cert = _db_cert(db_session)
    with pytest.raises(pc.CertificationError) as e:
        pc.set_gate(db_session, cert, "G01", "PASS", actor="legal", reference="")
    assert e.value.code == "GATE_REFERENCE_REQUIRED"
    with pytest.raises(pc.CertificationError):
        pc.set_gate(db_session, cert, "G01", "NOT_APPLICABLE", actor="legal", reference="x")


def test_optimistic_version_conflict(db_session):
    cert = _db_cert(db_session)
    with pytest.raises(pc.CertificationError) as e:
        pc.set_gate(db_session, cert, "G01", "PASS", actor="x", reference="r", expected_version=cert.version - 1)
    assert e.value.code == "VERSION_CONFLICT"


def test_tuple_is_unique_and_scope_is_required(db_session):
    _db_cert(db_session)
    with pytest.raises(pc.CertificationError):
        pc.create_certification(db_session, provider_id="", feed_id="f", market_code="US", actor="e")
    with pytest.raises(pc.CertificationError):
        pc.create_certification(db_session, provider_id="p", feed_id="f", market_code="US", actor="e", rank=1)


# -- suspension and reinstatement (SS15.3, RB-03, C08, C44, C45) ------------------------------------------

def _live_cert(db):
    db.add(SourceRightRegistry(source_id="rentcast", source_name_internal="RentCast", territories=["US"],
                               acquisition_mode="LICENSED_API", status="ACTIVE", permitted_fields=[],
                               legal_approved=True, security_approved=True, display_permitted=True))
    db.flush()
    cert = _db_cert(db)
    _evidence_and_signatures(db, cert)
    pc.decide(db, cert, decision=pc.SCOPED_GA_GO, approved_scope=["DISCOVER", "DISPLAY"], decided_by="cto", expires_at=FUTURE)
    return cert


def test_suspension_throws_the_source_kill_switch_at_once(db_session):  # C44
    cert = _live_cert(db_session)
    pc.suspend(db_session, cert, reason="credential leaked", actor="sre", trigger="DATA_LEAK")
    assert cert.lifecycle_state == pc.SUSPENDED and cert.approved_scope == [] and cert.suspended_from == pc.CERTIFIED
    assert db_session.query(SourceRightRegistry).filter_by(source_id="rentcast").one().kill_switch is True
    assert not pc.can_enable(cert, "DISCOVER", "US", datetime.now(timezone.utc), flags_on=True)


def test_re_enable_after_suspension_without_recertification_is_denied(db_session):  # C45
    cert = _live_cert(db_session)
    pc.suspend(db_session, cert, reason="licence withdrawn", actor="legal", trigger="LEGAL_TAKEDOWN")
    for target in (pc.CERTIFIED, pc.PILOT_RESTRICTED, pc.PILOT_INTERNAL):
        with pytest.raises(pc.CertificationError):
            pc.transition(db_session, cert, target, actor="eng")
    with pytest.raises(pc.CertificationError):
        pc.decide(db_session, cert, decision=pc.SCOPED_GA_GO, approved_scope=["DISCOVER"], decided_by="cto", expires_at=FUTURE)
    with pytest.raises(pc.CertificationError) as e:
        pc.recertify(db_session, cert, regression_pack_ref="run-1", legal_evidence_ref="", trust_evidence_ref="t", actor="eng")
    assert e.value.code == "RECERTIFICATION_EVIDENCE_REQUIRED"


def test_recertification_starts_a_new_cycle_and_enables_nothing(db_session):
    cert = _live_cert(db_session)
    pc.suspend(db_session, cert, reason="x", actor="sre", trigger="CRITICAL_API_CHANGE")
    pc.recertify(db_session, cert, regression_pack_ref="run-1", legal_evidence_ref="legal-2", trust_evidence_ref="trust-2",
                 actor="eng")
    assert cert.cycle == 2 and cert.lifecycle_state == pc.PILOT_INTERNAL and cert.approved_scope == []
    assert pc.failing_gates(cert) and pc.valid_signoffs(db_session, cert) == {}
    assert not pc.can_enable(cert, "DISCOVER", "US", datetime.now(timezone.utc), flags_on=True)


def test_a_revoked_certification_is_closed(db_session):
    cert = _live_cert(db_session)
    pc.suspend(db_session, cert, reason="terminated", actor="legal", trigger="SOURCE_ACCESS_REVOKED", revoke=True)
    assert cert.lifecycle_state == pc.REVOKED and cert.revoked_at is not None
    with pytest.raises(pc.CertificationError):
        pc.recertify(db_session, cert, regression_pack_ref="a", legal_evidence_ref="b", trust_evidence_ref="c", actor="e")


def test_triggers_suspend_every_certification_of_the_provider(db_session):
    cert = _live_cert(db_session)
    assert pc.apply_trigger(db_session, "rentcast", "LEGAL_TAKEDOWN", detail="notice 7") == 1
    assert cert.lifecycle_state == pc.SUSPENDED
    with pytest.raises(pc.CertificationError):
        pc.apply_trigger(db_session, "rentcast", "MADE_UP")


def test_a_source_with_no_certification_is_still_stopped_by_a_trigger(db_session):
    db_session.add(SourceRightRegistry(source_id="demo2", source_name_internal="Demo", territories=["US"],
                                       acquisition_mode="LICENSED_API", status="ACTIVE", permitted_fields=[]))
    db_session.flush()
    assert pc.apply_trigger(db_session, "demo2", "DATA_LEAK") == 0
    assert db_session.query(SourceRightRegistry).filter_by(source_id="demo2").one().kill_switch is True


def test_expired_certification_and_expired_licence_are_swept(db_session):  # C08
    cert = _live_cert(db_session)
    assert pc.expire_due(db_session, now=FUTURE + timedelta(days=1)) == 1
    assert cert.lifecycle_state == pc.SUSPENDED
    # licence expiry on the registry row suspends the certification even before the certification expires
    cert3 = pc.create_certification(db_session, provider_id="rentcast", feed_id="f2", market_code="US", actor="e",
                                    contract_version="v9")
    cert3.lifecycle_state = pc.PILOT_RESTRICTED
    row = db_session.query(SourceRightRegistry).filter_by(source_id="rentcast").one()
    row.licence_expires_at = NOW - timedelta(days=1)
    assert pc.sweep_licences(db_session, now=NOW) == 1
    assert cert3.lifecycle_state == pc.SUSPENDED


# -- request-path registry and the website gate ------------------------------------------------------

def test_registry_denies_by_default_and_follows_a_suspension():
    assert pc.certifications.blockers("rentcast", ["US"]) == ["NO_CERTIFICATION"]  # nothing loaded (and nothing in db)
    pc.certifications._cache = {"rentcast": [_cert_dict()]}
    assert pc.certifications.blockers("rentcast", ["US"], now=NOW) == []
    assert pc.certifications.blockers("rentcast", ["GB"], now=NOW) == ["NO_CERTIFICATION_FOR_MARKET"]  # cross-region
    pc.certifications._cache = {"rentcast": [_cert_dict(lifecycle_state=pc.SUSPENDED)]}
    assert "STATE_SUSPENDED" in pc.certifications.blockers("rentcast", ["US"], now=NOW)


def test_website_gate_hides_uncertified_sources_only_when_enforced(monkeypatch):
    from types import SimpleNamespace

    from app.services.external_candidate_gate import filter_external

    registry._cache = {"demo": {"source_id": "demo", "tier": "B", "allow_fallback": True, "masking_permitted": True,
                                "is_active": True, "acquisition_mode": "LICENSED_API", "territories": ["US"],
                                "permitted_fields": ["approx_location"], "cache_ttl_seconds": 86400}}
    card = SimpleNamespace(source_id="demo")
    assert filter_external([card], [None], now=NOW).dropped == []  # default: unchanged behaviour
    monkeypatch.setattr(settings, "external_require_certification", True)
    pc.certifications._cache = {}
    dropped = filter_external([card], [None], now=NOW).dropped
    assert dropped and dropped[0][1].startswith("NOT_CERTIFIED")
    pc.certifications._cache = {"demo": [_cert_dict(provider_id="demo")]}
    assert filter_external([card], [None], now=NOW).dropped == []
    pc.certifications._cache = {"demo": [_cert_dict(provider_id="demo", lifecycle_state=pc.SUSPENDED)]}
    assert filter_external([card], [None], now=NOW).dropped


# -- provenance and environment (SS5): C03, C10, C11, C12 --------------------------------------------------

def test_sandbox_and_fixture_records_are_never_live(monkeypatch):  # C10, C11
    assert source_environment("demo") == "SANDBOX"
    assert source_environment("rentcast", {"is_fixture": True}) == "SANDBOX"
    assert classify("SANDBOX", certification=_cert_dict(), market="US") == SANDBOX_ONLY
    assert may_reach_controlled_ui(SANDBOX_ONLY) is False


def test_only_certified_production_data_is_prod_eligible():
    assert classify("PRODUCTION", certification=_cert_dict(), market="US") == PROD_ELIGIBLE
    assert classify("PRODUCTION", certification=_cert_dict(), market="GB") != PROD_ELIGIBLE
    assert classify("PRODUCTION", certification=None, market="US") != PROD_ELIGIBLE
    assert classify("NON_PRODUCTION", certification=_cert_dict(), market="US") != PROD_ELIGIBLE
    assert may_reach_controlled_ui(PROD_ELIGIBLE) and not may_reach_controlled_ui("DISCOVERED_UNVERIFIED")


def test_observations_record_provenance(db_session):
    from app.services.external_evidence import record_observations
    from app.services.external_providers import ExternalCandidate

    fields = {f: None for f in ExternalCandidate.__dataclass_fields__}
    cand = ExternalCandidate(**{**fields, "external_id": "L-1", "source_id": "demo"}) if "source_id" in fields \
        else ExternalCandidate(**{**fields, "external_id": "L-1"})
    assert record_observations(db_session, "demo", [cand]) == 1
    row = db_session.query(ExternalObservation).one()
    assert row.source_environment == "SANDBOX" and row.classification_state == "SANDBOX_ONLY"
    assert row.ingest_job_id and row.schema_version == schema_fingerprint(ExternalCandidate.__dataclass_fields__)


def test_schema_drift_marks_the_certification_unreviewed_and_stops_the_feature(db_session):  # C03
    cert = _live_cert(db_session)
    cert.source_schema_version = schema_fingerprint(["id", "price"])
    assert check_schema_drift(db_session, "rentcast", "US", schema_fingerprint(["id", "price"])) is False
    assert cert.lifecycle_state == pc.CERTIFIED
    assert check_schema_drift(db_session, "rentcast", "US", schema_fingerprint(["id", "price", "newField"])) is True
    assert cert.lifecycle_state == pc.DEGRADED and "SCHEMA_DRIFT" in cert.suspension_reason
    assert not pc.can_enable(cert, "DISCOVER", "US", datetime.now(timezone.utc), flags_on=True)


def test_fingerprint_ignores_order():
    assert schema_fingerprint(["a", "b"]) == schema_fingerprint(["b", "a", "a"])


def test_a_provider_key_in_a_client_payload_is_caught(monkeypatch):  # C12
    assert contains_secret('{"rentcast_api_key": "abcd1234efgh5678ijkl"}')
    assert contains_secret("window.cfg = {k: 'live-key-0123456789'}", known_secrets=["live-key-0123456789"])
    assert contains_secret("sk_" + "live_" + "a" * 24)  # built in pieces so no key-shaped literal sits in the source
    assert not contains_secret("<div>Private room in Dallas</div>")


# -- availability latency (SS7.1): C23-C28 -----------------------------------------------------------------

def test_suppression_latency_counts_only_received_events(db_session):
    now = datetime.now(timezone.utc)
    for i, secs in enumerate([1, 2, 3, 4, 400]):
        db_session.add(SourceEventReceipt(source_id="partner", event_id=f"e{i}", event_type="source.listing.removed",
                                          outcome="applied", received_at=now, occurred_at=now - timedelta(hours=5),
                                          public_suppressed_at=now + timedelta(seconds=secs)))
    db_session.add(SourceEventReceipt(source_id="partner", event_id="late", event_type="source.listing.changed",
                                      outcome="applied", received_at=now))  # not a suppression: ignored
    db_session.flush()
    report = suppression_report(db_session, "partner")
    assert report["events"] == 5 and report["p95_seconds"] == 400 and report["within_target"] is False
    assert suppression_report(db_session, "nobody")["within_target"] is None


# -- the internal API (SS19.1) -----------------------------------------------------------------------------

BASE = "/internal/v1/provider-certifications"


@pytest.fixture
def api(client, db_session):
    """Calls as a signed-in super admin. ``actor`` is the admin's email: each distinct actor is a distinct account."""
    from tests.conftest import _make_admin, auth_admin_cookie

    counter = iter(range(1000))
    admins: dict[str, object] = {}

    def call(method, path, body=None, *, actor="eng-1@test.com", role="super_admin", key=True):
        headers = {}
        cookies = None
        if actor is not None:
            if (actor, role) not in admins:
                admins[(actor, role)] = _make_admin(db_session, email=actor if "@" in actor else f"{actor}@test.com", role=role)
            cookies = auth_admin_cookie(admins[(actor, role)])
        if key is True and method == "post":
            headers["Idempotency-Key"] = f"key-{next(counter):08d}"
        elif isinstance(key, str):
            headers["Idempotency-Key"] = key
        return client.request(method.upper(), path, json=body, headers=headers, cookies=cookies)

    return call


def _create(api, **kw):
    body = {"provider_id": "rentcast", "feed_id": "rentcast-rentals", "market_code": "US", "contract_version": "v1", **kw}
    return api("post", BASE, body)


def test_api_needs_a_signed_in_super_admin(api):
    assert api("get", f"{BASE}/1/evidence", actor=None).status_code == 401
    assert api("post", BASE, {}, actor=None).status_code == 401
    assert api("get", f"{BASE}/1/evidence", actor="plain@test.com", role="admin").status_code == 403  # no operator role either


def test_api_writes_need_an_idempotency_key_and_replay_returns_the_first_result(api, db_session):
    body = {"provider_id": "rentcast", "feed_id": "f", "market_code": "us"}
    assert api("post", BASE, body, key=False).status_code == 400
    first = api("post", BASE, body, key="same-key-0001")
    again = api("post", BASE, body, key="same-key-0001")
    assert first.status_code == 201 and again.json()["id"] == first.json()["id"] and again.json()["replayed"] is True
    assert db_session.query(ProviderCertification).count() == 1
    clash = api("post", BASE, {**body, "feed_id": "other"}, key="same-key-0001")
    assert clash.status_code == 409 and clash.json()["detail"] == "IDEMPOTENCY_KEY_REUSED"
    assert db_session.query(CertificationReceipt).count() == 1  # the receipt is kept


def test_api_rejects_unknown_fields_and_duplicate_tuples(api):
    assert api("post", BASE, {"provider_id": "x", "feed_id": "f", "market_code": "US", "approve_me": True}).status_code == 422
    assert _create(api).status_code == 201
    dup = _create(api)
    assert dup.status_code == 409 and dup.json()["detail"]["refused"] == "ALREADY_EXISTS"


def _api_ready_cert(api):
    cid = _create(api).json()["id"]
    gates = {g: {"result": "PASS", "reference": f"E-{g}"} for g in pc.GATES[:-1]}
    res = api("post", f"{BASE}/{cid}/assess", {
        "gates": gates, "rights_matrix": _rights(), "rights_version": "R1",
        "dimension_scores": {k: 95 for k in pc.WEIGHTS},
        "sample_counts": {"records_reviewed": 250, "days_observed": 20, "submarkets": 3, "validated_rooms": 99,
                          "auto_labelled_rooms": 100, "confirmed_availability_observations": 700, "false_available_count": 0},
    })
    assert res.status_code == 200, res.text
    return cid, res


def _api_evidence_and_signatures(api, cid):
    for code in pc.EVIDENCE_CODES:
        assert api("post", f"{BASE}/{cid}/evidence", {"code": code, "artifact_ref": f"v://{code}", "content": code}).status_code == 201
    for i, role in enumerate(pc.SIGNER_ROLES):
        who = "cto@test.com" if role == "GLOBAL_CTO" else f"person-{i}@test.com"
        r = api("post", f"{BASE}/{cid}/signoffs", {"role": role, "decision": "APPROVE", "reference": "ref"}, actor=who)
        assert r.status_code == 201, r.text


DECISION = {"decision": "SCOPED_GA_GO", "approved_scope": ["DISCOVER", "DISPLAY"], "expires_at": FUTURE.isoformat()}


def test_api_assessment_reports_what_is_missing(api):
    cid, res = _api_ready_cert(api)
    assert res.json()["assessment"]["supported_decision"] == pc.INTERNAL_PILOT_GO  # evidence manifest still empty
    assert set(res.json()["assessment"]["missing_evidence"]) == set(pc.RESTRICTED_EVIDENCE)


def test_api_full_flow_to_certified_then_suspend_and_recertify(api):
    cid, _ = _api_ready_cert(api)
    _api_evidence_and_signatures(api, cid)
    done = api("post", f"{BASE}/{cid}/decision", DECISION, actor="cto@test.com")
    assert done.status_code == 200 and done.json()["lifecycle_state"] == "CERTIFIED"
    view = api("get", f"{BASE}/{cid}/evidence").json()
    assert not view["missing_for_ga"] and not view["missing_signers"] and len(view["manifest"]) == 11
    health = api("get", "/internal/v1/provider-feeds/rentcast-rentals/health").json()
    assert health["certifications"][0]["lifecycle_state"] == "CERTIFIED"
    sus = api("post", f"{BASE}/{cid}/suspend", {"reason": "leak", "trigger": "DATA_LEAK"})
    assert sus.json()["lifecycle_state"] == "SUSPENDED"
    rec = api("post", f"{BASE}/{cid}/recertify", {"regression_pack_ref": "a", "legal_evidence_ref": "b", "trust_evidence_ref": "c"})
    assert rec.json()["lifecycle_state"] == "PILOT_INTERNAL" and rec.json()["cycle"] == 2


def test_api_decision_needs_the_ctos_own_signature(api):
    cid, _ = _api_ready_cert(api)
    early = api("post", f"{BASE}/{cid}/decision", DECISION, actor="cto@test.com")
    assert early.status_code == 409 and early.json()["detail"]["refused"] == "CTO_SIGNATURE_REQUIRED"


def test_api_decision_by_someone_other_than_the_signed_cto_is_refused(api):
    cid, _ = _api_ready_cert(api)
    _api_evidence_and_signatures(api, cid)
    wrong = api("post", f"{BASE}/{cid}/decision", DECISION, actor="someone-else@test.com")
    assert wrong.status_code == 409 and wrong.json()["detail"]["refused"] == "CTO_SIGNATURE_REQUIRED"


def test_api_refuses_unknown_evidence_code(api):
    cid, _ = _api_ready_cert(api)
    assert api("post", f"{BASE}/{cid}/evidence", {"code": "E99", "artifact_ref": "v", "content": "c"}).status_code == 409


def test_api_refuses_one_signer_for_two_roles(api):
    cid, _ = _api_ready_cert(api)
    assert api("post", f"{BASE}/{cid}/signoffs", {"role": "QA", "decision": "APPROVE", "reference": "r"}, actor="x@test.com").status_code == 201
    clash = api("post", f"{BASE}/{cid}/signoffs", {"role": "SRE", "decision": "APPROVE", "reference": "r"}, actor="x@test.com")
    assert clash.status_code == 409 and clash.json()["detail"]["refused"] == "SEPARATION_OF_DUTIES"


def test_api_refuses_an_unknown_trigger(api):
    cid, _ = _api_ready_cert(api)
    assert api("post", f"{BASE}/{cid}/suspend", {"reason": "x", "trigger": "NOT_A_TRIGGER"}).status_code == 409


def test_api_refuses_recertification_without_evidence(api):
    cid, _ = _api_ready_cert(api)
    thin = api("post", f"{BASE}/{cid}/recertify", {"regression_pack_ref": "a", "legal_evidence_ref": "", "trust_evidence_ref": "c"})
    assert thin.status_code == 409


def test_api_unknown_ids_are_404(api):
    assert api("get", f"{BASE}/9999/evidence").status_code == 404
    assert api("get", "/internal/v1/provider-feeds/nope/health").status_code == 404


# -- runtime checks: C03 drift from a real fetch, C12 bundle scan, C25 SLO alert, C32 completeness, C43 cost --

from app.models.audit import AuditEvent  # noqa: E402
from app.services import certification_runtime as rt  # noqa: E402
from app.services import source_budget  # noqa: E402
from app.services.external_provenance import scan_client_sources  # noqa: E402


@pytest.fixture
def _runtime(monkeypatch, tmp_path):
    rt.reset()
    monkeypatch.setattr(source_budget, "usage_path", lambda: tmp_path / "usage.json")
    yield
    rt.reset()


def test_a_fetch_fingerprint_comes_from_the_raw_field_names(_runtime):  # C03
    rt.note_fetch("rentcast", ["id", "price"], rows=3, limit=10)
    rt.note_fetch("rentcast", ["price", "bedrooms"], rows=3, limit=10)
    assert rt.observed_fingerprint("rentcast") == schema_fingerprint(["id", "price", "bedrooms"])
    assert rt.observed_fingerprint("never-fetched") is None


def test_the_rentcast_adapter_reports_what_it_received(_runtime, monkeypatch):  # C03, C32
    import httpx

    from app.services.external_providers import RentCastProvider

    monkeypatch.setattr(settings, "rentcast_api_key", "k")
    rows = [{"id": f"L{i}", "city": "Dallas", "formattedAddress": "1 A St", "price": 900, "propertyType": "Apartment"} for i in range(3)]
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=rows))
    with httpx.Client(transport=transport) as c:
        RentCastProvider().search(c, city="Dallas", limit=10)
    assert rt.observed_fingerprint("rentcast") == schema_fingerprint({k for r in rows for k in r})
    assert rt.last_fetch_complete("rentcast") is True
    with httpx.Client(transport=transport) as c:
        RentCastProvider().search(c, city="Dallas", limit=3)
    assert rt.last_fetch_complete("rentcast") is False  # a full page: more may exist, no completeness claim


def test_the_sweep_degrades_a_certification_whose_provider_changed_its_schema(db_session, _runtime):  # C03
    cert = _live_cert(db_session)
    cert.source_schema_version = schema_fingerprint(["id", "price"])
    rt.note_fetch("rentcast", ["id", "price", "surprise"], rows=1, limit=10)
    assert rt.run_checks(db_session)["drifts"] == 1
    assert cert.lifecycle_state == pc.DEGRADED


def test_a_failed_fetch_is_never_complete(_runtime):  # C32
    rt.note_fetch("rentcast", ["id"], rows=0, limit=10, ok=False)
    assert rt.last_fetch_complete("rentcast") is False


def test_the_frontend_source_ships_no_provider_key():  # C12
    from pathlib import Path

    src = Path(__file__).resolve().parents[2] / "src"
    assert src.is_dir()
    known = [settings.rentcast_api_key, settings.domain_api_key, ""]
    assert scan_client_sources(src, known) == []


def test_the_bundle_scan_flags_a_leaked_key(tmp_path):  # C12
    (tmp_path / "a.ts").write_text("const k = process.env.RENTCAST_API_KEY;")
    (tmp_path / "b.ts").write_text("const c = {apiKey: 'abcd1234efgh5678ijkl9'}")
    (tmp_path / "c.ts").write_text("const v = process.env.NEXT_PUBLIC_RENTCAST_API_KEY;")
    (tmp_path / "d.ts").write_text("const real = 'live-secret-value-123';")
    (tmp_path / "ok.ts").write_text("export const x = 1;")
    found = scan_client_sources(tmp_path, ["live-secret-value-123"])
    joined = "\n".join(found)
    for needle in ("a.ts: server-only", "b.ts: key-shaped", "c.ts: public variable", "d.ts: configured secret"):
        assert needle in joined
    assert "ok.ts" not in joined


def test_a_slow_suppression_raises_one_alert_a_day(db_session, _runtime):  # C25
    _live_cert(db_session)
    now = datetime.now(timezone.utc)
    db_session.add(SourceEventReceipt(source_id="rentcast", event_id="slow", event_type="source.listing.removed",
                                      outcome="applied", received_at=now, public_suppressed_at=now + timedelta(seconds=900)))
    db_session.flush()
    assert rt.run_checks(db_session)["slo_breaches"] == 1
    assert rt.run_checks(db_session)["slo_breaches"] == 0
    assert db_session.query(AuditEvent).filter_by(action="certification.suppression_slo_breach").count() == 1


def test_cost_anomaly_codes(_runtime, tmp_path):  # C43
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    assert rt.budget_alert("rentcast", 0, now) is None  # no cap, no budget
    assert rt.budget_alert("rentcast", 45, now) is None
    for _ in range(6):
        source_budget.try_consume("rentcast", 45, now)
    assert rt.budget_alert("rentcast", 45, now) == "BUDGET_RATE_ANOMALY"  # 6 calls by day 2 of 31
    late = datetime(2026, 12, 30, tzinfo=timezone.utc)
    for _ in range(30):
        source_budget.try_consume("rentcast", 45, now)
    assert rt.budget_alert("rentcast", 45, late) == "BUDGET_80_PERCENT"
    for _ in range(20):
        source_budget.try_consume("rentcast", 45, now)
    assert rt.budget_alert("rentcast", 45, late) == "BUDGET_EXHAUSTED"
