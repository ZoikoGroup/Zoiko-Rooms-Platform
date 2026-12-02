"""Step-up: a recent sign-in is required before a renter authorizes or releases a disclosure (ZR-EXT-OC-002 SS9.2).

The session token already carries its issue time (``iat``). ``require_recent_auth`` allows the call only when that is
within ``STEP_UP_MAX_AGE_SECONDS``; otherwise it answers 403 ``STEP_UP_REQUIRED`` and the client asks for the password
again (``POST /api/users/step-up``), which hands back a fresh session. A cookie stolen from an idle browser, or a
long-open tab, therefore cannot release a renter's details on its own.
"""

from __future__ import annotations

import time

from fastapi import Cookie, Depends, HTTPException, status

from app.api.deps import USER_COOKIE_NAME, get_current_user
from app.core.config import settings
from app.core.security import decode_access_token_claims
from app.models.user_account import UserAccount

STEP_UP_REQUIRED = {"code": "STEP_UP_REQUIRED", "message": "Please confirm your password to continue."}


def require_recent_auth(
    user: UserAccount = Depends(get_current_user),
    zoiko_user_token: str | None = Cookie(default=None, alias=USER_COOKIE_NAME),
) -> UserAccount:
    claims = decode_access_token_claims(zoiko_user_token or "") or {}
    issued = claims.get("iat")
    if not isinstance(issued, (int, float)) or time.time() - issued > settings.step_up_max_age_seconds:
        raise HTTPException(status.HTTP_403_FORBIDDEN, STEP_UP_REQUIRED)
    return user
