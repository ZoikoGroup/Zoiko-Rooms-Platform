"""Signed zero-match proof (ZR-SEARCH-003 D01, SS11.2, T02/T03/T45).

External discovery may only start from a *successful, complete* internal search
that found zero eligible rooms. The orchestrator signs that fact; the external
branch refuses to run without a valid, unexpired proof for the same filters.
A failed or incomplete internal search never yields a proof (INDETERMINATE).
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.config import settings

# A proof is only good for the search that produced it.
PROOF_TTL = timedelta(minutes=10)


def filter_hash(criteria: dict[str, Any]) -> str:
    """Stable hash of the hard-filter criteria (order-independent)."""
    canonical = json.dumps(criteria, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def web_criteria(query: Any) -> dict[str, Any]:
    """The hard filters a website zero-match proof is bound to."""
    return {
        "q": (query.q or "").strip().lower(),
        "city": (query.city or "").strip().lower(),
        "country": (query.country or "").strip().lower(),
        "min_price": query.min_price,
        "max_price": query.max_price,
        "room_type": (query.room_type or "").strip().lower(),
    }


@dataclass(frozen=True)
class ZeroMatchProof:
    search_id: str
    filter_hash: str
    snapshot_version: str
    eligible_count: int
    checked_at: datetime
    signature: str


def _sign(search_id: str, fhash: str, snapshot: str, count: int, checked_at: datetime) -> str:
    msg = f"{search_id}|{fhash}|{snapshot}|{count}|{checked_at.isoformat()}".encode()
    return hmac.new(settings.jwt_secret.encode(), msg, hashlib.sha256).hexdigest()


def snapshot_version(now: datetime | None = None) -> str:
    """Versioned search watermark, e.g. ``idx-20261123T1405``."""
    return "idx-" + (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M")


def sign_zero_match(search_id: str, criteria: dict[str, Any], eligible_count: int) -> ZeroMatchProof:
    if eligible_count != 0:
        raise ValueError("a zero-match proof can only be issued for zero eligible rooms")
    now = datetime.now(timezone.utc)
    fhash = filter_hash(criteria)
    snap = snapshot_version(now)
    return ZeroMatchProof(search_id, fhash, snap, 0, now, _sign(search_id, fhash, snap, 0, now))


def verify_zero_match(
    proof: ZeroMatchProof | None, criteria: dict[str, Any], now: datetime | None = None
) -> bool:
    """True only for an untampered, unexpired proof matching these filters."""
    if proof is None or proof.eligible_count != 0:
        return False
    now = now or datetime.now(timezone.utc)
    if now - proof.checked_at > PROOF_TTL or proof.checked_at > now + timedelta(seconds=5):
        return False
    if proof.filter_hash != filter_hash(criteria):
        return False
    expected = _sign(proof.search_id, proof.filter_hash, proof.snapshot_version, 0, proof.checked_at)
    return hmac.compare_digest(expected, proof.signature)
