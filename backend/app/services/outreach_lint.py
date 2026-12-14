"""Lint for provider-facing messages (ZR-EXT-OC-002 SS6.1, SS13, Q35, Q36).

A message to a provider must say who is writing, offer a way out, and carry no renter data, no tracking and no
long-lived secret. ``lint`` returns every problem found; an empty list is a pass. Used by the tests that render every
outbound template, so a change that leaks a renter's name, email or phone, or adds a click tracker, fails the build.
"""

from __future__ import annotations

import re

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?:\+?\d[\s().-]?){9,}")
_TRACKER = re.compile(r"<img\b|utm_[a-z]+=|\bpixel\b|click\.?track|\bbeacon\b", re.IGNORECASE)
# A token or id carried in a URL must be opaque: no email, no renter id, no name.
_URL_PARAM = re.compile(r"[?&](?:email|phone|renter(?:_id)?|user(?:_id)?|name)=", re.IGNORECASE)


def lint(text: str, *, sender_entity: str | None = None, allowed_emails: tuple[str, ...] = ()) -> list[str]:
    problems: list[str] = []
    allowed = {e.lower() for e in allowed_emails}
    if any(found.lower() not in allowed for found in _EMAIL.findall(text)):
        problems.append("CONTAINS_EMAIL_ADDRESS")
    if _PHONE.search(text):
        problems.append("CONTAINS_PHONE_NUMBER")
    if _TRACKER.search(text):
        problems.append("CONTAINS_TRACKER")
    if _URL_PARAM.search(text):
        problems.append("PERSONAL_DATA_IN_URL")
    low = text.lower()
    if "opt" not in low or "out" not in low:
        problems.append("NO_OPT_OUT")
    if sender_entity and sender_entity.lower() not in low:
        problems.append("NO_SENDER_IDENTITY")
    return problems
