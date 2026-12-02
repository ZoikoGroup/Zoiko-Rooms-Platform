"""An account made through Google sign-in has no password until the person sets one.

Wherever the product asks for a password (signing in with one, confirming a sensitive action, changing the email,
closing the account), ``require_password`` stops such an account with a message that says how to set one. The reset link
is sent by email, so it proves the person owns the address; setting a password turns the flag back on.
"""

from __future__ import annotations

from fastapi import HTTPException, status

NO_PASSWORD_SET = {
    "code": "NO_PASSWORD_SET",
    "message": (
        "Your account was created with Google, so it has no password yet. Choose \"Forgot password\" (or "
        "\"Set a password\" in Settings) to set one by email, then try again."
    ),
}


def require_password(user: object, *, http_status: int = status.HTTP_400_BAD_REQUEST) -> None:
    if getattr(user, "has_password", True) is False:
        raise HTTPException(http_status, dict(NO_PASSWORD_SET))
