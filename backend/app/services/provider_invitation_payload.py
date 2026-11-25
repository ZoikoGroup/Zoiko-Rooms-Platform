"""Anonymized provider invitation payload (ZR-SEARCH-003 SS8, T20, T21).

Before a provider responds only coarse demand may be shared. The payload is a
closed allow-list: any other key, or any value that looks like contact data,
is rejected. Budget and move-in are bucketed, and a demand that could single
out one renter is suppressed.
"""

from __future__ import annotations

import re
from typing import Any

ALLOWED_KEYS = frozenset(
    {"area", "budget_band", "move_in_month", "room_type", "invitation_code"}
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?:\+?\d[\s().-]?){7,}")
_URL = re.compile(r"https?://|www\.", re.I)
BUDGET_STEP = 100  # currency units; bands are [n*step, (n+1)*step)
MIN_COHORT = 5


class PayloadRejected(ValueError):
    pass


def budget_band(monthly_budget: float, step: int = BUDGET_STEP) -> str:
    lo = int(monthly_budget // step) * step
    return f"{lo}-{lo + step}"


def move_in_month(iso_date: str) -> str:
    """Reduce an exact date to its month so a unique date can't identify anyone."""
    return iso_date[:7]


def build_payload(*, area: str, monthly_budget: float, move_in_iso: str, room_type: str,
                  invitation_code: str, cohort_size: int) -> dict[str, str]:
    """Build a safe payload, or refuse when the demand is too unique (T21)."""
    if cohort_size < MIN_COHORT:
        raise PayloadRejected("DEMAND_TOO_UNIQUE")
    payload = {
        "area": area,
        "budget_band": budget_band(monthly_budget),
        "move_in_month": move_in_month(move_in_iso),
        "room_type": room_type,
        "invitation_code": invitation_code,
    }
    validate_payload(payload)
    return payload


def validate_payload(payload: dict[str, Any]) -> None:
    """Schema gate used on every send (T20): closed keys, no contact data."""
    extra = set(payload) - ALLOWED_KEYS
    if extra:
        raise PayloadRejected(f"FIELD_NOT_ALLOWED:{sorted(extra)[0]}")
    for key, value in payload.items():
        text = str(value)
        numeric_field = key in ("budget_band", "move_in_month")  # digits, but not phone numbers
        if _EMAIL.search(text) or _URL.search(text) or (not numeric_field and _PHONE.search(text)):
            raise PayloadRejected(f"CONTACT_DATA_IN:{key}")
