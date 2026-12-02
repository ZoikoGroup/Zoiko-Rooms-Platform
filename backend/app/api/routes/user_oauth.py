"""Sign in with Google.

    GET /api/users/oauth/google/start?next=...   sends the browser to Google
    GET /api/users/oauth/google/callback         Google sends it back here with a one-time code

Both are browser navigations, so a failed sign-in is a redirect to the login page with ``?error=<code>`` (the page
turns the code into a plain message), never a raw JSON error. Nothing is sent to Google, and no sign-in can start,
until GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET are set.
"""

from __future__ import annotations

import logging
from urllib.parse import quote

from fastapi import APIRouter, Cookie, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.api.routes.user_auth import _set_user_cookie
from app.core.config import settings
from app.db.session import get_db
from app.services import google_oauth as g

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/users/oauth", tags=["user-oauth"])

_STATE_PATH = "/api/users/oauth"


def safe_next(next_path: str | None) -> str:
    """Where to send the person afterwards: only the visitor's own search or an account page (no open redirect)."""
    n = (next_path or "").strip()
    if not n or n.startswith("//") or "://" in n or "\\" in n:
        return ""
    return n if (n == "/find-a-room" or n.startswith("/find-a-room?") or n.startswith("/account/")) else ""


def _login(error: str) -> RedirectResponse:
    response = RedirectResponse(f"{settings.frontend_url.rstrip('/')}/account/login?error={quote(error)}", status_code=302)
    response.delete_cookie(g.STATE_COOKIE, path=_STATE_PATH, domain=settings.cookie_domain or None)
    return response


@router.get("/google/start")
def google_start(next: str | None = Query(default=None, max_length=500)) -> RedirectResponse:
    if not g.configured():
        return _login("google_not_configured")
    state, cookie = g.make_state(safe_next(next))
    response = RedirectResponse(g.authorize_url(state), status_code=302)
    response.set_cookie(
        key=g.STATE_COOKIE, value=cookie, max_age=g.STATE_TTL_SECONDS, httponly=True, path=_STATE_PATH,
        secure=settings.cookie_secure, samesite="lax", domain=settings.cookie_domain or None,
    )
    return response


@router.get("/google/callback")
def google_callback(
    code: str | None = Query(default=None, max_length=2000),
    state: str | None = Query(default=None, max_length=200),
    error: str | None = Query(default=None, max_length=100),
    state_cookie: str | None = Cookie(default=None, alias=g.STATE_COOKIE),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if not g.configured():
        return _login("google_not_configured")
    if error:  # the person pressed Cancel at Google (or Google refused)
        return _login("google_denied")
    try:
        next_path = g.read_state(state_cookie, state)
        if not code:
            raise g.OAuthError("code_missing")
        profile = g.fetch_profile(code)
        user = g.sign_in(db, profile)
    except g.OAuthError as exc:  # nothing was written before any of these stops; the session is simply discarded
        logger.info("google sign-in stopped: %s", exc.code)
        return _login(exc.code)
    destination = f"{settings.frontend_url.rstrip('/')}{safe_next(next_path) or '/account'}"
    response = RedirectResponse(destination, status_code=302)
    _set_user_cookie(response, user.email)
    response.delete_cookie(g.STATE_COOKIE, path=_STATE_PATH, domain=settings.cookie_domain or None)
    return response
