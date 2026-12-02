"""External conversion state machine (ZR-SEARCH-003 SS9, T20-T33, T41-T42).

Pure, side-effect-free rules; persistence and audit are the caller's job.
Transitions are explicit, forward-only and idempotent: repeating the transition
a case already made is a no-op, anything not listed is refused.
"""

from __future__ import annotations

from dataclasses import dataclass

STATES = (
    "DISCOVERED", "RIGHTS_CLEARED", "DEDUPED", "PROVIDER_IDENTIFIED",
    "OUTREACH_APPROVED", "INVITED", "RESPONDED", "TERMS_PROPOSED",
    "TERMS_ACCEPTED", "AGREEMENT_EXECUTED", "VERIFICATION_PENDING",
    "PROVIDER_VERIFIED", "RENTER_PERMISSION_REQUESTED",
    "RENTER_PERMISSION_GRANTED", "INTRODUCTION_AUTHORIZED",
    "INTRODUCTION_RELEASED",
)
TERMINALS = (
    "SOURCE_BLOCKED", "DUPLICATE", "SUPPRESSED", "DECLINED", "EXPIRED",
    "INVALID_AUTHORITY", "LEGAL_BLOCKED", "CONSENT_REFUSED", "NO_RESPONSE",
    "UNAVAILABLE", "FRAUD_REJECTED", "CLOSED",
)
ALL_STATES = STATES + TERMINALS

# Each state may only advance to the next one in the chain, or to a terminal.
_NEXT = {s: STATES[i + 1] for i, s in enumerate(STATES[:-1])}


class TransitionError(ValueError):
    pass


def can_transition(current: str, target: str) -> bool:
    if current in TERMINALS or current not in ALL_STATES or target not in ALL_STATES:
        return False
    if target in TERMINALS:
        return True
    return _NEXT.get(current) == target


def transition(current: str, target: str) -> str:
    """Return the new state. Re-applying the state already held is idempotent."""
    if current == target and current in ALL_STATES:
        return current
    if not can_transition(current, target):
        raise TransitionError(f"illegal transition {current} -> {target}")
    return target


# --- release gates (D04, SS11.2 releaseIntroduction) ------------------------


@dataclass(frozen=True)
class ReleaseFacts:
    market_approved: bool = False
    source_rights_valid: bool = False
    agreement_executed_effective: bool = False
    agreement_signature_verified: bool = False
    provider_verified_for_property: bool = False
    sublet_permission_current: bool = True  # only relevant to subletters
    renter_permission_granted: bool = False
    renter_permission_revoked: bool = False
    suppressed_or_revoked: bool = False
    fraud_flag: bool = False
    provider_suspended: bool = False
    cross_region_transfer_approved: bool = True
    room_still_available: bool = True  # False once the source reports it gone or stale (SR-10)
    state: str = "DISCOVERED"


def release_blockers(f: ReleaseFacts) -> list[str]:
    """Every failed gate. Empty list means release may proceed. Fails closed:
    each gate must be affirmatively true."""
    checks = (
        (f.market_approved, "MARKET_NOT_APPROVED"),
        (f.source_rights_valid, "SOURCE_RIGHTS_INVALID"),
        (f.agreement_executed_effective, "AGREEMENT_NOT_EXECUTED"),
        (f.agreement_signature_verified, "AGREEMENT_SIGNATURE_UNVERIFIED"),
        (f.provider_verified_for_property, "PROVIDER_NOT_VERIFIED"),
        (f.sublet_permission_current, "SUBLET_PERMISSION_REVOKED"),
        (f.renter_permission_granted and not f.renter_permission_revoked, "RENTER_PERMISSION_MISSING"),
        (not f.suppressed_or_revoked, "SUPPRESSED_OR_REVOKED"),
        (not f.fraud_flag, "FRAUD_FLAG"),
        (not f.provider_suspended, "PROVIDER_SUSPENDED"),
        (f.cross_region_transfer_approved, "CROSS_REGION_TRANSFER_BLOCKED"),
        (f.room_still_available, "ROOM_UNAVAILABLE_OR_STALE"),
        (f.state == "INTRODUCTION_AUTHORIZED", "CASE_NOT_AUTHORIZED"),
    )
    return [code for ok, code in checks if not ok]
