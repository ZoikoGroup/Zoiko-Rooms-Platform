"""In-house signing of the provider agreement (the ``internal`` e-sign adapter).

Follows the project's own simple e-signature pattern (crud/leasing.py
``_apply_signature``, method SIMPLE_ESIGN): a signature is evidence, not a
checkbox. Here the evidence is: proof the signer controls the contact the link
was emailed to (a signed, expiring, per-agreement link), the exact document
they were shown (SHA-256 of the immutable snapshot), a typed full legal name, an
explicit acceptance, and when/where it happened.

Execution then goes through the SAME path as a vendor callback
(``esign_webhook.apply_event``), so there is one place where an agreement
becomes EXECUTED. Whether a simple e-signature is enforceable for a given market
is a Legal decision recorded in that market's Schedule A; a vendor adapter can be
used instead without changing anything else.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_release import ProviderAgreement
from app.services.esign_webhook import apply_event
from app.services.provider_agreement_text import is_placeholder

TOKEN_TTL_DAYS = 14
INTERNAL_ENVELOPE_PREFIX = "int-"


class SigningDenied(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _key() -> bytes:
    return f"{settings.jwt_secret}:zr-agreement-signing".encode()


def make_signing_token(agreement_id: int, *, ttl_days: int = TOKEN_TTL_DAYS, now: float | None = None) -> str:
    payload = f"ag:{agreement_id}:{int((now if now is not None else time.time()) + ttl_days * 86400)}"
    sig = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:40]
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=") + "." + sig


def read_signing_token(token: str, *, now: float | None = None) -> int:
    try:
        encoded, sig = token.split(".", 1)
        payload = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
        kind, agreement_id, expires = payload.split(":")
    except (ValueError, UnicodeDecodeError):
        raise SigningDenied("LINK_INVALID") from None
    expected = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:40]
    if kind != "ag" or not hmac.compare_digest(sig, expected):
        raise SigningDenied("LINK_INVALID")
    if int(expires) < (now if now is not None else time.time()):
        raise SigningDenied("LINK_EXPIRED")
    return int(agreement_id)


def signing_link(agreement_id: int) -> str:
    return f"{settings.email_site_url}/provider/agreement?token={make_signing_token(agreement_id)}"


def _signable(db: Session, token: str) -> ProviderAgreement:
    agreement = db.get(ProviderAgreement, read_signing_token(token))
    if agreement is None or not (agreement.envelope_ref or "").startswith(INTERNAL_ENVELOPE_PREFIX):
        raise SigningDenied("LINK_INVALID")
    if agreement.status == "EXECUTED":
        raise SigningDenied("ALREADY_SIGNED")
    if agreement.status != "DRAFT" or not agreement.document_text or not agreement.document_hash:
        raise SigningDenied("NOT_SIGNABLE")
    return agreement


def view(db: Session, token: str) -> dict:
    """What the signer is shown: the exact text and its hash."""
    a = _signable(db, token)
    return {"document_text": a.document_text, "document_hash": a.document_hash,
            "terms_version": a.terms_version, "market": a.market_code}


def sign(
    db: Session, token: str, *, typed_name: str, accepted: bool, document_hash: str,
    ip: str = "", user_agent: str = "",
) -> ProviderAgreement:
    a = _signable(db, token)
    name = " ".join((typed_name or "").split())
    if not accepted:
        raise SigningDenied("ACCEPTANCE_REQUIRED")
    if len(name) < 3 or " " not in name or is_placeholder(name):
        raise SigningDenied("FULL_NAME_REQUIRED")
    if not hmac.compare_digest(document_hash or "", a.document_hash):
        raise SigningDenied("DOCUMENT_CHANGED")  # the signer must have seen exactly this text
    a.signed_name = name[:200]
    a.signature_evidence = {
        "method": "SIMPLE_ESIGN",
        "contact_control": "emailed_signing_link",
        "document_hash": a.document_hash,
        "terms_version": a.terms_version,
        "accepted": True,
        "ip": ip[:64],
        "user_agent": user_agent[:300],
        "signed_at": datetime.now(timezone.utc).isoformat(),
    }
    db.flush()
    apply_event(db, json.dumps({"envelope_ref": a.envelope_ref, "status": "completed"}).encode())
    return a


def decline(db: Session, token: str) -> None:
    a = _signable(db, token)
    apply_event(db, json.dumps({"envelope_ref": a.envelope_ref, "status": "declined"}).encode())
