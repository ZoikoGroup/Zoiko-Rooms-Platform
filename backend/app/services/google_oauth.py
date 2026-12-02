"""Sign in with Google (OAuth 2.0 authorization-code flow, server side).

The browser is sent to Google; Google sends it back to our callback with a one-time ``code``. The server then
exchanges that code for an access token over TLS using the client secret, and asks Google who the person is. Nothing
the browser carries is trusted for identity: only what Google's own servers answer to our server.

* ``state`` ties the callback to the browser that started the sign-in (a signed, short-lived cookie holds it), so a
  forged callback is refused.
* A Google account is identified by its ``sub``. An existing password account is linked by email ONLY when Google
  says the email is verified; otherwise the sign-in is refused, so nobody can take over an account by claiming its
  email at a provider that has not verified it.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from jose import JWTError, jwt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.crud.user import create_user
from app.models.user_account import UserAccount
from app.models.user_social_identity import UserSocialIdentity

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
PROVIDER = "google"
STATE_COOKIE = "zoiko_oauth_state"
STATE_TTL_SECONDS = 600


class OAuthError(Exception):
    """A sign-in that must stop. ``code`` is safe to show the visitor (it is mapped to a plain message)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class GoogleProfile:
    subject: str
    email: str
    email_verified: bool
    name: str


def configured() -> bool:
    return bool(settings.google_oauth_client_id and settings.google_oauth_client_secret)


def redirect_uri() -> str:
    """The callback address registered with Google. It is on the API, so it uses the public API address."""
    return f"{settings.public_api_url.rstrip('/')}/api/users/oauth/google/callback"


def make_state(next_path: str | None) -> tuple[str, str]:
    """(state value, signed cookie value). The cookie proves this browser started the sign-in."""
    state = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    cookie = jwt.encode(
        {"state": state, "next": next_path or "", "exp": now + timedelta(seconds=STATE_TTL_SECONDS)},
        settings.jwt_secret, algorithm=settings.jwt_algorithm,
    )
    return state, cookie


def read_state(cookie: str | None, state: str | None) -> str:
    """The ``next`` path stored with this state, or an OAuthError when the callback is not from this browser's sign-in."""
    if not cookie or not state:
        raise OAuthError("state_missing")
    try:
        claims = jwt.decode(cookie, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError:
        raise OAuthError("state_expired") from None
    if not secrets.compare_digest(str(claims.get("state") or ""), state):
        raise OAuthError("state_mismatch")
    return str(claims.get("next") or "")


def authorize_url(state: str) -> str:
    return AUTHORIZE_URL + "?" + urlencode({
        "client_id": settings.google_oauth_client_id, "redirect_uri": redirect_uri(), "response_type": "code",
        "scope": "openid email profile", "state": state, "prompt": "select_account", "access_type": "online",
    })


def fetch_profile(code: str, *, client: httpx.Client | None = None) -> GoogleProfile:
    """Exchange the one-time code for a token, then ask Google who this is. Both calls go from our server to Google."""
    own = client is None
    http = client
    try:
        if http is None:
            http = httpx.Client(timeout=15.0)
        token = http.post(TOKEN_URL, data={
            "code": code, "client_id": settings.google_oauth_client_id, "client_secret": settings.google_oauth_client_secret,
            "redirect_uri": redirect_uri(), "grant_type": "authorization_code",
        })
        if token.status_code != 200:
            raise OAuthError("code_rejected")
        access = (token.json() or {}).get("access_token")
        if not access:
            raise OAuthError("code_rejected")
        info = http.get(USERINFO_URL, headers={"Authorization": f"Bearer {access}"})
        if info.status_code != 200:
            raise OAuthError("profile_unavailable")
        data: dict[str, Any] = info.json() or {}
    except OAuthError:
        raise
    except Exception:  # noqa: BLE001 - any network or parsing failure is a failed sign-in, never a partial one
        raise OAuthError("google_unreachable") from None
    finally:
        if own and http is not None:
            http.close()
    subject, email = str(data.get("sub") or ""), str(data.get("email") or "").strip().lower()
    if not subject or not email:
        raise OAuthError("profile_incomplete")
    verified = data.get("email_verified")
    return GoogleProfile(subject, email, verified is True or str(verified).lower() == "true", str(data.get("name") or "").strip())


def _existing_account(db: Session, email: str) -> UserAccount | None:
    """The account registered with this email, whatever capitals it was typed in: registration keeps the address as typed
    and Google always sends it in lower case, so an exact match would miss "Ann.Asker@Gmail.com" and create a second account.
    When several differ only by case, the verified one (else the oldest) is used."""
    rows = db.scalars(select(UserAccount).where(func.lower(UserAccount.email) == email.lower()).order_by(UserAccount.id)).all()
    if not rows:
        return None
    return next((r for r in rows if r.email_verified), rows[0])


def sign_in(db: Session, profile: GoogleProfile) -> UserAccount:
    """The account for this Google person: the one already linked, else an existing account with the same VERIFIED
    email (linked now), else a new account. A refused sign-in raises OAuthError and changes nothing."""
    now = datetime.now(timezone.utc)
    identity = db.query(UserSocialIdentity).filter_by(provider=PROVIDER, subject=profile.subject).first()
    if identity is not None:
        user = db.get(UserAccount, identity.user_id)
        if user is None:
            raise OAuthError("account_missing")
    else:
        if not profile.email_verified:
            raise OAuthError("email_not_verified")  # never link or create from an email Google has not verified
        user = _existing_account(db, profile.email)
        if user is not None and not user.email_verified:
            # Anyone can register an address they do not own, with a password only they know. The real owner now proves
            # the address through Google, so that earlier password (and any session made with it) must stop working.
            user.hashed_password = hash_password(secrets.token_urlsafe(32) + "aA1!")
            user.password_changed_at = user.sessions_revoked_at = now
            user.has_password = False
        if user is None:
            # A new account. It has no usable password (a random one nobody knows); the person signs in with Google,
            # or sets a password later through "Forgot password". The phone number is collected later in the product.
            user = create_user(db, profile.email, secrets.token_urlsafe(32) + "aA1!", profile.name or profile.email.split("@")[0], "")
            user.has_password = False
        identity = UserSocialIdentity(user_id=user.id, provider=PROVIDER, subject=profile.subject, email_at_link=profile.email)
        db.add(identity)
    if not user.is_active:
        raise OAuthError("account_deactivated")
    if profile.email_verified and not user.email_verified and user.email.lower() == profile.email:
        user.email_verified = True  # Google has verified this mailbox
    identity.last_login_at = now
    db.commit()
    db.refresh(user)
    return user
