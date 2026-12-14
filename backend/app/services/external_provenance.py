"""Source provenance and environment controls (ZR-EXT-GATE-003 SS5).

* ``classify`` decides whether an observation can ever count as live: a sandbox, demo, fixture or
  hand-typed record is SANDBOX_ONLY and is never live proof (C10, C11). A real production observation
  is only DISCOVERED_UNVERIFIED; ``PROD_ELIGIBLE`` needs an enabling certification for that market.
* ``schema_fingerprint`` / ``check_schema_drift`` -- a silent provider schema change marks the
  certification unreviewed and stops the feature (C03). Unknown fields can never imply a verified state.
* ``contains_secret`` -- a provider key must stay server side (C12): a client-bound payload or config
  with a key in it is rejected.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.external_candidate_fields import is_fixture
from app.services.provider_certification import (
    DEGRADED, ENABLING_STATES, certification_for, evaluate_enable, _audit, _bump,
)

SANDBOX_ONLY, DISCOVERED_UNVERIFIED, PROD_ELIGIBLE = "SANDBOX_ONLY", "DISCOVERED_UNVERIFIED", "PROD_ELIGIBLE"
ENV_PRODUCTION, ENV_NON_PRODUCTION, ENV_SANDBOX = "PRODUCTION", "NON_PRODUCTION", "SANDBOX"

_SANDBOX_SOURCES = ("demo", "sandbox", "fixture")


def source_environment(source_id: str, record: Any = None) -> str:
    """Where this record came from: SANDBOX for demo/manual/fixture data, else the running environment."""
    if str(source_id or "").lower() in _SANDBOX_SOURCES:
        return ENV_SANDBOX
    if source_id == "rentcast" and settings.rentcast_manual_mode:
        return ENV_SANDBOX  # hand-typed listings are test data
    if isinstance(record, dict) and is_fixture(record):
        return ENV_SANDBOX
    if record is not None and not isinstance(record, dict) and any(
        getattr(record, k, False) is True for k in ("is_test", "is_fixture", "fixture", "test_record")
    ):
        return ENV_SANDBOX
    return ENV_PRODUCTION if settings.is_production else ENV_NON_PRODUCTION


def classify(environment: str, *, certification: Any = None, market: str | None = None) -> str:
    """The observation's classification state. PROD_ELIGIBLE is rare on purpose: real production data from a
    provider with an enabling certification for DISCOVER in this market. Everything else stays unverified."""
    if environment == ENV_SANDBOX:
        return SANDBOX_ONLY
    if environment == ENV_PRODUCTION and certification is not None and market:
        if not evaluate_enable(certification, "DISCOVER", market, flags_on=None):
            return PROD_ELIGIBLE
    return DISCOVERED_UNVERIFIED


def may_reach_controlled_ui(classification_state: str) -> bool:
    """Only certified production-eligible records flow to a controlled surface (SS5.3)."""
    return classification_state == PROD_ELIGIBLE


def schema_fingerprint(field_names: Iterable[str]) -> str:
    """Stable hash of the set of field names a provider returned. Order does not matter."""
    names = sorted({str(n) for n in field_names})
    return hashlib.sha256("|".join(names).encode()).hexdigest()


def check_schema_drift(db: Session, provider_id: str, market: str, observed_fingerprint: str) -> bool:
    """Compare what the provider returns now with what was certified. Returns True when it drifted.

    On drift an enabling certification becomes DEGRADED (not enabling), so the affected feature stops until a
    person reviews it; a provider with no recorded schema is treated as unreviewed too. The fingerprint of the
    reviewed schema is never silently replaced here (C03)."""
    cert = certification_for(db, provider_id, market)
    if cert is None:
        return False
    if not cert.source_schema_version:
        return False  # nothing to compare yet; G03/G08 stay UNKNOWN until a schema is recorded
    if cert.source_schema_version == observed_fingerprint:
        return False
    if cert.lifecycle_state in ENABLING_STATES:
        cert.suspended_from, cert.lifecycle_state = cert.lifecycle_state, DEGRADED
        cert.suspension_reason = "SCHEMA_DRIFT: provider schema changed; unreviewed"
        _bump(cert)
        _audit(db, "schema_drift", cert, f"expected={cert.source_schema_version[:12]};seen={observed_fingerprint[:12]}")
    return True


_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|secret|token|authorization|bearer)['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9._\-]{16,}"),
    re.compile(r"\b[a-f0-9]{32,}\b"),
    re.compile(r"\bsk_(live|test)_[A-Za-z0-9]{10,}"),
)


def contains_secret(text: str, known_secrets: Iterable[str] = ()) -> bool:
    """True when ``text`` (a client bundle, a config sent to a browser, a log line) carries a provider key.
    ``known_secrets`` are the exact configured keys; empty strings are ignored."""
    if not text:
        return False
    for secret in known_secrets:
        if secret and len(secret) >= 8 and secret in text:
            return True
    return any(p.search(text) for p in _SECRET_PATTERNS)


# -- C12: provider keys never reach a client bundle ---------------------------------------------------------

_QUOTED_SECRET = re.compile(r"(?i)(api[_-]?key|secret|token|authorization|bearer)['\"]?\s*[:=]\s*['\"][A-Za-z0-9._\-]{16,}['\"]")
_SCAN_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".json", ".html", ".css")
_PROVIDER_KEY_NAMES = ("RENTCAST_API_KEY", "DOMAIN_API_KEY", "TRADEME_CONSUMER_SECRET", "SOURCE_OPERATOR_TOKEN",
                       "ESIGN_API_KEY", "STRIPE_SECRET_KEY")


def scan_client_sources(root: str | Path, known_secrets: Iterable[str] = ()) -> list[str]:
    """Findings (``path: reason``) in browser-shipped source under ``root``: a configured key value, a key-shaped
    literal, a server-only variable name, or a ``NEXT_PUBLIC_`` variable that names a secret. Test files and
    node_modules are skipped. An empty list means the bundle source is clean (SS5.3 production key in mobile app)."""
    root = Path(root)
    secrets = [k for k in known_secrets if k and len(k) >= 8]
    findings: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix not in _SCAN_SUFFIXES or "node_modules" in path.parts:
            continue
        if ".test." in path.name or ".spec." in path.name or "__tests__" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        if any(secret in text for secret in secrets):
            findings.append(f"{rel}: configured secret value")
        if _QUOTED_SECRET.search(text) or _SECRET_PATTERNS[2].search(text):
            findings.append(f"{rel}: key-shaped literal")
        for name in _PROVIDER_KEY_NAMES:
            if name in text:
                findings.append(f"{rel}: server-only variable {name}")
        # A restricted browser map key is meant to be public; a listing provider, e-sign, payment or operator secret is not.
        if re.search(r"NEXT_PUBLIC_[A-Z0-9_]*(RENTCAST|DOMAIN|TRADEME|ESIGN|OPERATOR|STRIPE_SECRET|SECRET)", text):
            findings.append(f"{rel}: public variable names a secret")
    return findings
