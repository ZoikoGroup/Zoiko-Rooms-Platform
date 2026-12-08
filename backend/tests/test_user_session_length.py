"""Customer sign-in length: 24 hours by default, 30 days with "Remember me".

The Android app is the website, so without "Remember me" app users were signed out
every day. A re-issued cookie (password change, "sign out other sessions") keeps the
length the person chose at sign-in."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_access_token, decode_access_token_claims
from tests.conftest import USER_COOKIE, _make_user

DAY = 24 * 60 * 60


def _max_age(response) -> int:
    header = response.headers["set-cookie"]
    part = next(p for p in header.split(";") if p.strip().lower().startswith("max-age="))
    return int(part.split("=")[1])


def _lifetime(token: str) -> int:
    claims = decode_access_token_claims(token)
    return claims["exp"] - claims["iat"]


def _login(client, db_session: Session, email: str, **extra):
    _make_user(db_session, email=email)
    db_session.commit()
    return client.post("/api/users/login", json={"email": email, "password": "password123", **extra})


def test_login_without_remember_lasts_24_hours(client, db_session: Session):
    r = _login(client, db_session, "short@test.com")
    assert r.status_code == 200, r.text
    assert _max_age(r) == settings.jwt_expire_minutes * 60 == DAY
    token = r.cookies[USER_COOKIE]
    assert abs(_lifetime(token) - DAY) <= 1
    assert "rem" not in decode_access_token_claims(token)


def test_login_with_remember_lasts_30_days(client, db_session: Session):
    r = _login(client, db_session, "long@test.com", remember=True)
    assert r.status_code == 200, r.text
    assert _max_age(r) == 30 * DAY
    token = r.cookies[USER_COOKIE]
    assert abs(_lifetime(token) - 30 * DAY) <= 1
    assert decode_access_token_claims(token)["rem"] is True
    # The long session is a normal session.
    assert client.get("/api/users/me", cookies={USER_COOKIE: token}).status_code == 200


def test_sign_out_other_sessions_keeps_remember_me(client, db_session: Session):
    user = _make_user(db_session, email="keep@test.com")
    db_session.commit()
    token = create_access_token(subject=user.email, token_type="user", expire_minutes=30 * 24 * 60, remember=True)
    r = client.post("/api/users/sessions/revoke-others", cookies={USER_COOKIE: token})
    assert r.status_code == 200, r.text
    assert _max_age(r) == 30 * DAY


def test_password_change_keeps_a_short_session_short(client, db_session: Session):
    user = _make_user(db_session, email="pw-short@test.com")
    db_session.commit()
    token = create_access_token(subject=user.email, token_type="user")
    r = client.put(
        "/api/users/password",
        json={"currentPassword": "password123", "newPassword": "brand-new-pw"},
        cookies={USER_COOKIE: token},
    )
    assert r.status_code == 200, r.text
    assert _max_age(r) == DAY
