"""Introduction release gateway (ZR-SEARCH-003 D04, SS9, SS11.2; T28-T33, T42).

``release_introduction`` evaluates every gate atomically and, only when all
pass, mints a one-time token scoped to one provider, one case and one renter
permission. Only the token's SHA-256 is stored. ``redeem_token`` consumes it
exactly once. Raw identity documents are never releasable.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.external_release import (
    ExternalConversionCase,
    IntroductionRelease,
    ProviderAgreement,
    RenterDisclosurePermission,
)
from app.services.external_conversion import ReleaseFacts, release_blockers, transition

# Proposed default; the final value is a market-policy decision (SS9).
TOKEN_TTL = timedelta(hours=24)
# Fields that may never be released through the gateway (T31).
FORBIDDEN_FIELDS = frozenset(
    {"id_document", "passport", "drivers_license", "national_id", "selfie", "ssn", "bank_details"}
)


class ReleaseDenied(Exception):
    def __init__(self, reasons: list[str]):
        super().__init__(",".join(reasons))
        self.reasons = reasons


@dataclass(frozen=True)
class ReleaseResult:
    release_id: int
    token: str  # shown once; only its hash is stored
    fields_disclosed: list[str]
    expires_at: datetime


def _aware(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def release_introduction(
    db: Session,
    *,
    case: ExternalConversionCase,
    permission: RenterDisclosurePermission,
    agreement: ProviderAgreement,
    requested_fields: list[str],
    market_approved: bool,
    source_rights_valid: bool,
    provider_verified_for_property: bool,
    sublet_permission_current: bool = True,
    suppressed_or_revoked: bool = False,
    fraud_flag: bool = False,
    provider_suspended: bool = False,
    cross_region_transfer_approved: bool = True,
    room_still_available: bool = True,
) -> ReleaseResult:
    now = datetime.now(timezone.utc)
    reasons: list[str] = []

    # Scope: the permission, agreement and case must all belong together.
    if permission.case_id != case.id or agreement.case_id != case.id:
        reasons.append("SCOPE_MISMATCH")
    if permission.provider_ref != agreement.provider_ref:
        reasons.append("PROVIDER_MISMATCH")

    perm_expiry = _aware(permission.expires_at)
    agr_expiry = _aware(agreement.effective_until)
    facts = ReleaseFacts(
        market_approved=market_approved,
        source_rights_valid=source_rights_valid,
        agreement_executed_effective=agreement.status == "EXECUTED"
        and (agr_expiry is None or agr_expiry > now),
        agreement_signature_verified=agreement.signature_verified,
        provider_verified_for_property=provider_verified_for_property,
        sublet_permission_current=sublet_permission_current,
        renter_permission_granted=permission.granted_at is not None
        and (perm_expiry is None or perm_expiry > now),
        renter_permission_revoked=permission.revoked_at is not None,
        suppressed_or_revoked=suppressed_or_revoked,
        fraud_flag=fraud_flag,
        provider_suspended=provider_suspended,
        cross_region_transfer_approved=cross_region_transfer_approved,
        room_still_available=room_still_available,
        state=case.state,
    )
    reasons += release_blockers(facts)

    asked = {f.lower() for f in requested_fields}
    if asked & FORBIDDEN_FIELDS:
        reasons.append("FORBIDDEN_FIELD")
    if not asked <= {f.lower() for f in (permission.field_set or [])}:
        reasons.append("FIELD_NOT_PERMITTED")
    if not asked:
        reasons.append("NO_FIELDS_REQUESTED")
    if reasons:
        raise ReleaseDenied(sorted(set(reasons)))

    token = secrets.token_urlsafe(32)
    row = IntroductionRelease(
        case_id=case.id,
        permission_id=permission.id,
        agreement_id=agreement.id,
        recipient=agreement.provider_ref,
        allowed_fields=sorted(asked),
        policy_snapshot={"terms_version": agreement.terms_version, "market": agreement.market_code,
                         "checked_at": now.isoformat()},
        token_hash=_hash(token),
        expires_at=now + TOKEN_TTL,
    )
    db.add(row)
    case.state = transition(case.state, "INTRODUCTION_RELEASED")
    case.state_history = [*(case.state_history or []), {"to": case.state, "at": now.isoformat()}]
    db.flush()
    return ReleaseResult(row.id, token, row.allowed_fields, row.expires_at)


def redeem_token(db: Session, token: str, *, recipient: str) -> IntroductionRelease:
    """Consume a release token once. Replays, expiry and wrong recipient are
    denied (T32)."""
    row = db.query(IntroductionRelease).filter_by(token_hash=_hash(token)).first()
    if row is None:
        raise ReleaseDenied(["TOKEN_INVALID"])
    if row.recipient != recipient:
        raise ReleaseDenied(["RECIPIENT_MISMATCH"])
    if row.revoked_at is not None:
        raise ReleaseDenied(["RELEASE_REVOKED"])  # withdrawn by the renter, or authority / agreement ended
    if row.used_at is not None:
        raise ReleaseDenied(["TOKEN_ALREADY_USED"])
    if _aware(row.expires_at) <= datetime.now(timezone.utc):
        raise ReleaseDenied(["TOKEN_EXPIRED"])
    row.used_at = datetime.now(timezone.utc)
    db.flush()
    return row
