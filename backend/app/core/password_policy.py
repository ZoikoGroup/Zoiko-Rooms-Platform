"""Password strength rules for a password somebody CHOOSES (registering, resetting, changing).

One place, one list of plain-language requirements, shared by the register, reset and change endpoints. Signing in is not
checked here (an older, weaker password must still let its owner in so they can change it). The frontend shows the same
list live (src/lib/password-policy.ts); this server check is the one that counts, because the form can be bypassed.

A password must have:
  * 8 to 72 characters (72 bytes is where the hashing method stops reading),
  * a lowercase letter, an uppercase letter, a number and a symbol,
  * no character repeated four or more times in a row ("aaaa"),
  * not be a very common password ("Password1!", "Welcome123#"),
  * not contain the person's email name or their own name (when known).
"""

from __future__ import annotations

import re

from fastapi import HTTPException, status

MIN_LENGTH = 8
MAX_BYTES = 72

# The letters-only core of very common passwords. "Password123!", "P@ssw0rd" and "Welcome2026#" reduce to these.
COMMON_CORES = frozenset({
    "password", "passw", "pass", "passwd", "pwd", "qwerty", "qwertyuiop", "asdfgh", "asdfghjkl", "zxcvbn", "zxcvbnm",
    "welcome", "admin", "administrator", "letmein", "iloveyou", "abc", "abcdef", "monkey", "dragon", "master", "login",
    "sunshine", "princess", "football", "baseball", "superman", "batman", "trustno", "shadow", "michael", "jennifer",
    "changeme", "test", "tester", "testing", "guest", "user", "hello", "secret", "freedom", "whatever", "starwars",
    "zoiko", "zoikorooms", "zoikorealty", "rooms", "rental", "rentals",
})
# Letters people swap for numbers and symbols ("P@ssw0rd" is "password"), so these are undone before comparing.
_LEET = str.maketrans({"@": "a", "4": "a", "0": "o", "1": "l", "3": "e", "$": "s", "5": "s", "7": "t"})
COMMON_NUMERIC = frozenset({"12345678", "123456789", "1234567890", "11111111", "00000000", "87654321", "12341234"})


def problems(password: str, *, email: str = "", name: str = "") -> list[str]:
    """Every rule the password breaks, in plain words (empty list = strong enough)."""
    pw = password or ""
    out: list[str] = []
    if len(pw) < MIN_LENGTH:
        out.append(f"use at least {MIN_LENGTH} characters")
    if len(pw.encode("utf-8")) > MAX_BYTES:
        out.append(f"use no more than {MAX_BYTES} characters")
    if not re.search(r"[a-z]", pw):
        out.append("add a lowercase letter")
    if not re.search(r"[A-Z]", pw):
        out.append("add an uppercase letter")
    if not re.search(r"\d", pw):
        out.append("add a number")
    if not re.search(r"[^A-Za-z0-9]", pw):
        out.append("add a symbol such as ! ? # $ %")
    if re.search(r"(.)\1{3,}", pw):
        out.append("avoid repeating the same character four or more times in a row")
    lowered = pw.lower()
    core = re.sub(r"[^a-z]", "", lowered.translate(_LEET))
    # a common word, or a common word with a few characters added to it ("Welcome2026#", "P@ssw0rd!")
    if lowered in COMMON_NUMERIC or any(core == w or (core.startswith(w) and len(core) - len(w) <= 3) for w in COMMON_CORES):
        out.append("choose something less common")
    local = (email or "").split("@")[0].lower()
    local_letters = re.sub(r"[^a-z]", "", local)
    names = [t for t in re.split(r"[^a-z]+", (name or "").lower()) if len(t) >= 4]
    if (len(local_letters) >= 4 and local_letters in re.sub(r"[^a-z]", "", lowered)) or any(t in lowered for t in names):
        out.append("do not include your name or email")
    return out


def require_strong(password: str, *, email: str = "", name: str = "") -> None:
    """400 with a clear list of what to fix when the password is not strong enough."""
    found = problems(password, email=email, name=name)
    if found:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {
                "code": "WEAK_PASSWORD",
                "message": "Choose a stronger password: " + "; ".join(found) + ".",
                "problems": found,
            },
        )
