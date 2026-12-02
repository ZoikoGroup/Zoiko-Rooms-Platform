"""Sign in with Google: state protection, account linking rules, and the two browser redirects."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.api.deps import USER_COOKIE_NAME
from app.api.routes.user_oauth import safe_next
from app.core.config import settings
from app.core.security import hash_password
from app.models.user_account import UserAccount
from app.models.user_social_identity import UserSocialIdentity
from app.services import google_oauth as g

REAL_CLIENT = httpx.Client
CB = "/api/users/oauth/google/callback"
START = "/api/users/oauth/google/start"


@pytest.fixture(autouse=True)
def _google(monkeypatch):
    monkeypatch.setattr(settings, "google_oauth_client_id", "client-id-123")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "client-secret-456")
    monkeypatch.setattr(settings, "public_api_url", "http://localhost:8001")
    monkeypatch.setattr(settings, "frontend_url", "http://localhost:3001")
    monkeypatch.setattr(settings, "jwt_secret", "x" * 40)


def _profile(**kw):
    base = dict(subject="g-sub-1", email="new.person@gmail.com", email_verified=True, name="New Person")
    base.update(kw)
    return g.GoogleProfile(**base)


def _google_answers(monkeypatch, *, token_status=200, info=None, info_status=200):
    calls = []

    def handler(request):
        calls.append((request.method, str(request.url), request.content.decode() if request.content else ""))
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(token_status, json={"access_token": "at-1"} if token_status == 200 else {"error": "invalid_grant"})
        return httpx.Response(info_status, json=info if info is not None else {})

    monkeypatch.setattr(g.httpx, "Client", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler)))
    return calls


# -- the start redirect -----------------------------------------------------------------------------------------

def test_start_sends_the_browser_to_google_with_a_state_and_sets_the_state_cookie(client):
    res = client.get(f"{START}?next=/find-a-room?city=Phoenix", follow_redirects=False)
    assert res.status_code == 302
    url = urlparse(res.headers["location"])
    q = parse_qs(url.query)
    assert url.netloc == "accounts.google.com" and q["client_id"] == ["client-id-123"]
    assert q["redirect_uri"] == ["http://localhost:8001/api/users/oauth/google/callback"]
    assert q["response_type"] == ["code"] and q["scope"] == ["openid email profile"] and q["state"][0]
    assert "client_secret" not in res.headers["location"]
    cookie = res.headers["set-cookie"]
    assert g.STATE_COOKIE in cookie and "httponly" in cookie.lower()


def test_start_is_a_login_page_message_when_google_is_not_set_up(client, monkeypatch):
    monkeypatch.setattr(settings, "google_oauth_client_secret", "")
    res = client.get(START, follow_redirects=False)
    assert res.status_code == 302 and res.headers["location"] == "http://localhost:3001/account/login?error=google_not_configured"


@pytest.mark.parametrize("value, expected", [
    ("/find-a-room?city=Phoenix&resume=interest", "/find-a-room?city=Phoenix&resume=interest"),
    ("/find-a-room", "/find-a-room"), ("/account/rentals", "/account/rentals"),
    ("https://evil.test/x", ""), ("//evil.test", ""), ("/admin", ""), ("/account", ""), (None, ""), ("/find-a-room\\x", ""),
])
def test_only_the_visitors_own_pages_are_followed_afterwards(value, expected):
    assert safe_next(value) == expected


# -- the callback: state protection --------------------------------------------------------------------------------

def _state(next_path="/find-a-room?city=Phoenix"):
    return g.make_state(next_path)


def test_a_callback_without_the_state_cookie_is_refused(client, monkeypatch):
    calls = _google_answers(monkeypatch)
    state, _ = _state()
    res = client.get(f"{CB}?code=abc&state={state}", follow_redirects=False)
    assert res.headers["location"].endswith("/account/login?error=state_missing") and calls == []  # Google was never asked


def test_a_callback_with_a_different_state_is_refused(client, monkeypatch):
    calls = _google_answers(monkeypatch)
    _, cookie = _state()
    res = client.get(f"{CB}?code=abc&state=forged", cookies={g.STATE_COOKIE: cookie}, follow_redirects=False)
    assert res.headers["location"].endswith("error=state_mismatch") and calls == []


def test_an_expired_or_tampered_state_cookie_is_refused(client, monkeypatch):
    _google_answers(monkeypatch)
    state, cookie = _state()
    res = client.get(f"{CB}?code=abc&state={state}", cookies={g.STATE_COOKIE: cookie[:-3] + "xyz"}, follow_redirects=False)
    assert res.headers["location"].endswith("error=state_expired")


def test_cancelling_at_google_returns_to_the_login_page(client):
    res = client.get(f"{CB}?error=access_denied", follow_redirects=False)
    assert res.headers["location"].endswith("error=google_denied")


# -- the callback: signing in -----------------------------------------------------------------------------------------

def _sign_in(client, monkeypatch, info, next_path="/find-a-room?city=Phoenix"):
    calls = _google_answers(monkeypatch, info=info)
    state, cookie = _state(next_path)
    res = client.get(f"{CB}?code=abc&state={state}", cookies={g.STATE_COOKIE: cookie}, follow_redirects=False)
    return res, calls


def test_a_new_google_person_gets_an_account_and_is_signed_in(client, db_session, monkeypatch):
    res, calls = _sign_in(client, monkeypatch, {"sub": "g-1", "email": "Ann.Asker@Gmail.com", "email_verified": True, "name": "Ann Asker"})
    assert res.status_code == 302 and res.headers["location"] == "http://localhost:3001/find-a-room?city=Phoenix"
    assert USER_COOKIE_NAME in res.headers["set-cookie"]
    user = db_session.query(UserAccount).filter_by(email="ann.asker@gmail.com").one()
    assert user.full_name == "Ann Asker" and user.email_verified is True and user.phone == "" and user.party_id
    assert db_session.query(UserSocialIdentity).filter_by(user_id=user.id, subject="g-1").count() == 1
    assert "client_secret=client-secret-456" in calls[0][2] and "code=abc" in calls[0][2]  # the secret goes server to Google only


def test_the_same_google_person_signs_in_again_without_a_second_account(client, db_session, monkeypatch):
    info = {"sub": "g-2", "email": "bob@gmail.com", "email_verified": True, "name": "Bob"}
    _sign_in(client, monkeypatch, info)
    res, _ = _sign_in(client, monkeypatch, {**info, "email": "bob.renamed@gmail.com"})  # the email changed at Google
    assert res.headers["location"].startswith("http://localhost:3001")
    assert db_session.query(UserAccount).count() == 1  # identified by Google's id, not the email
    assert db_session.query(UserSocialIdentity).one().last_login_at is not None


def test_an_existing_password_account_is_linked_only_when_google_verified_the_email(client, db_session, monkeypatch):
    existing = UserAccount(email="carol@gmail.com", hashed_password=hash_password("Password123!"), full_name="Carol", phone="+1 2125551234")
    db_session.add(existing)
    db_session.flush()
    res, _ = _sign_in(client, monkeypatch, {"sub": "g-3", "email": "carol@gmail.com", "email_verified": True, "name": "Carol G"})
    assert USER_COOKIE_NAME in res.headers["set-cookie"]
    assert db_session.query(UserAccount).count() == 1  # linked, not duplicated
    identity = db_session.query(UserSocialIdentity).one()
    assert identity.user_id == existing.id
    db_session.refresh(existing)
    assert existing.full_name == "Carol" and existing.phone == "+1 2125551234" and existing.email_verified is True  # nothing overwritten


def test_an_unverified_google_email_never_links_or_creates(client, db_session, monkeypatch):
    existing = UserAccount(email="dan@gmail.com", hashed_password=hash_password("Password123!"), full_name="Dan", phone="")
    db_session.add(existing)
    db_session.flush()
    res, _ = _sign_in(client, monkeypatch, {"sub": "g-4", "email": "dan@gmail.com", "email_verified": False, "name": "Not Dan"})
    assert res.headers["location"].endswith("error=email_not_verified") and USER_COOKIE_NAME not in res.headers.get("set-cookie", "")
    res2, _ = _sign_in(client, monkeypatch, {"sub": "g-5", "email": "nobody@gmail.com", "email_verified": False, "name": "N"})
    assert res2.headers["location"].endswith("error=email_not_verified")
    assert db_session.query(UserSocialIdentity).count() == 0 and db_session.query(UserAccount).count() == 1


def test_a_deactivated_account_cannot_sign_in_with_google(client, db_session, monkeypatch):
    db_session.add(UserAccount(email="eve@gmail.com", hashed_password=hash_password("Password123!"), full_name="Eve", phone="", is_active=False))
    db_session.flush()
    res, _ = _sign_in(client, monkeypatch, {"sub": "g-6", "email": "eve@gmail.com", "email_verified": True, "name": "Eve"})
    assert res.headers["location"].endswith("error=account_deactivated") and USER_COOKIE_NAME not in res.headers.get("set-cookie", "")


def test_without_a_next_page_the_person_lands_on_their_dashboard(client, monkeypatch):
    res, _ = _sign_in(client, monkeypatch, {"sub": "g-7", "email": "fay@gmail.com", "email_verified": True, "name": "Fay"}, next_path="")
    assert res.headers["location"] == "http://localhost:3001/account"


def test_a_malicious_next_is_ignored(client, monkeypatch):
    res, _ = _sign_in(client, monkeypatch, {"sub": "g-8", "email": "gus@gmail.com", "email_verified": True, "name": "Gus"}, next_path="https://evil.test")
    assert res.headers["location"] == "http://localhost:3001/account"


# -- Google's side failing ---------------------------------------------------------------------------------------------

def test_a_rejected_code_or_unreachable_google_is_a_login_page_message_and_changes_nothing(client, db_session, monkeypatch):
    _google_answers(monkeypatch, token_status=400)
    state, cookie = _state()
    res = client.get(f"{CB}?code=bad&state={state}", cookies={g.STATE_COOKIE: cookie}, follow_redirects=False)
    assert res.headers["location"].endswith("error=code_rejected")

    def boom(**kw):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(g.httpx, "Client", boom)
    res2 = client.get(f"{CB}?code=abc&state={state}", cookies={g.STATE_COOKIE: cookie}, follow_redirects=False)
    assert res2.headers["location"].endswith("error=google_unreachable")
    assert db_session.query(UserAccount).count() == 0 and db_session.query(UserSocialIdentity).count() == 0


def test_an_incomplete_profile_is_refused(client, monkeypatch):
    res, _ = _sign_in(client, monkeypatch, {"sub": "g-9"})
    assert res.headers["location"].endswith("error=profile_incomplete")


def test_the_state_cookie_is_removed_after_use(client, monkeypatch):
    res, _ = _sign_in(client, monkeypatch, {"sub": "g-10", "email": "hal@gmail.com", "email_verified": True, "name": "Hal"})
    assert any(g.STATE_COOKIE in c and "max-age=0" in c.lower() for c in res.headers.get_list("set-cookie"))
