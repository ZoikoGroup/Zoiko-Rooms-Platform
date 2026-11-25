"""Sealed handle for an external card shown on the public website
(ZR-SEARCH-003 SS6-8; ZR-AI-SEARCH-001 safe-card rules).

Visitor cards are never stored, and the card itself must not carry the
provider's contact, the source URL or the exact address. To let a *signed-in*
renter act on a card, the server hands the browser an opaque, encrypted,
short-lived handle that holds the card and its private source record. Only the
server can read it; opening a tampered, expired or foreign value fails closed.
"""

from __future__ import annotations

import dataclasses
import json
import time
from typing import Any

from cryptography.fernet import InvalidToken

from app.core.field_encryption import decrypt_text, encrypt_text
from app.schemas.external_search import ExternalCard
from app.services.external_providers import ExternalCandidate

HANDLE_TTL_SECONDS = 30 * 60
_VERSION = 1


class HandleInvalid(Exception):
    pass


def seal(card: ExternalCard, private: Any) -> str:
    """``private`` is an ExternalCandidate, a shared partner-feed
    ExternalOpportunity (kept by id), or None (a placeholder card)."""
    from app.models.external_search import ExternalOpportunity

    payload: dict[str, Any] = {
        "v": _VERSION,
        "exp": int(time.time()) + HANDLE_TTL_SECONDS,
        "card": card.model_dump(mode="json"),
        "cand": None,
        "opp_id": None,
    }
    if isinstance(private, ExternalOpportunity):
        payload["opp_id"] = private.id
    elif isinstance(private, ExternalCandidate):
        payload["cand"] = dataclasses.asdict(private)
    return encrypt_text(json.dumps(payload, separators=(",", ":")))


def open_handle(handle: str, *, now: float | None = None) -> tuple[ExternalCard, ExternalCandidate | None, int | None]:
    """Returns (card, candidate-or-None, shared-opportunity-id-or-None)."""
    try:
        # decrypt_text raises for anything that is not a genuine token of ours;
        # the legacy-plaintext fallback of decrypt_contact must NOT be used here.
        payload = json.loads(decrypt_text(handle))
        if payload.get("v") != _VERSION or payload["exp"] < (now if now is not None else time.time()):
            raise HandleInvalid("expired")
        card = ExternalCard.model_validate(payload["card"])
        cand = ExternalCandidate(**payload["cand"]) if payload.get("cand") else None
        return card, cand, payload.get("opp_id")
    except HandleInvalid:
        raise
    except (InvalidToken, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise HandleInvalid("invalid") from exc
