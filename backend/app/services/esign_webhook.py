"""Signed e-sign callback verification (ZR-PARTNER-001 SS9, ZR-SEARCH-003 T23, T42).

A provider "accept" button or screenshot never executes an agreement. Only a
callback carrying a valid HMAC signature over ``<timestamp>.<raw body>``, inside
the timestamp tolerance, for a known envelope, does. Replays are idempotent.
The secret comes from settings.esign_webhook_secret (ESIGN_WEBHOOK_SECRET in
.env); unset means every callback is rejected (fail closed).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_release import ExternalConversionCase, ProviderAgreement
from app.services.external_conversion import can_transition, transition

TOLERANCE_SECONDS = 300


class WebhookRejected(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def sign(secret: str, timestamp: int, body: bytes) -> str:
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def _parse_header(header: str | None) -> tuple[int, str]:
    try:
        parts = dict(p.split("=", 1) for p in (header or "").split(","))
        return int(parts["t"]), parts["v1"]
    except (KeyError, ValueError):
        raise WebhookRejected("SIGNATURE_MALFORMED")


def verify_signature(header: str | None, body: bytes, *, now: float | None = None) -> None:
    secret = settings.esign_webhook_secret
    if not secret:
        raise WebhookRejected("WEBHOOK_NOT_CONFIGURED")
    ts, provided = _parse_header(header)
    if abs((now if now is not None else time.time()) - ts) > TOLERANCE_SECONDS:
        raise WebhookRejected("TIMESTAMP_OUT_OF_TOLERANCE")
    if not hmac.compare_digest(sign(secret, ts, body), provided):
        raise WebhookRejected("SIGNATURE_INVALID")


def apply_event(db: Session, body: bytes) -> str:
    """Apply a verified event. Returns ``"applied"`` or ``"duplicate"``."""
    try:
        event = json.loads(body)
        envelope_ref, outcome = str(event["envelope_ref"]), str(event["status"]).lower()
    except (ValueError, KeyError, TypeError):
        raise WebhookRejected("PAYLOAD_INVALID")

    agreement = db.query(ProviderAgreement).filter_by(envelope_ref=envelope_ref).first()
    if agreement is None:
        raise WebhookRejected("UNKNOWN_ENVELOPE")  # no agreement is created from a callback
    case = db.get(ExternalConversionCase, agreement.case_id)
    now = datetime.now(timezone.utc)

    if outcome == "completed":
        if agreement.status == "EXECUTED" and agreement.signature_verified:
            return "duplicate"
        if agreement.status != "DRAFT":
            raise WebhookRejected("AGREEMENT_NOT_PENDING")
        agreement.status, agreement.signature_verified, agreement.executed_at = "EXECUTED", True, now
        if case.state == "TERMS_ACCEPTED":
            case.state = transition(case.state, "AGREEMENT_EXECUTED")
            case.state_history = [*(case.state_history or []), {"to": case.state, "at": now.isoformat()}]
    elif outcome in ("declined", "voided"):
        if agreement.status == "TERMINATED":
            return "duplicate"
        agreement.status = "TERMINATED"
        if can_transition(case.state, "DECLINED"):
            case.state = "DECLINED"
            case.state_history = [*(case.state_history or []), {"to": "DECLINED", "at": now.isoformat()}]
    else:
        raise WebhookRejected("STATUS_UNKNOWN")
    db.flush()
    return "applied"
