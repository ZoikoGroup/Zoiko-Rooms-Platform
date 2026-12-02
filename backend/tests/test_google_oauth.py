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


# -- someone who registered with an email and password, then signs in with Google ------------------------------

def test_an_account_registered_with_capitals_is_found_and_not_duplicated(client, db_session, monkeypatch):
    db_session.add(UserAccount(email="Ann.Asker@Gmail.com", hashed_password=hash_password("Password123!"), full_name="Ann", phone="+1 2125551234"))
    db_session.flush()
    res, _ = _sign_in(client, monkeypatch, {"sub": "g-11", "email": "ann.asker@gmail.com", "email_verified": True, "name": "Ann Google"})
    assert USER_COOKIE_NAME in res.headers["set-cookie"] and res.headers["location"].startswith("http://localhost:3001")
    assert db_session.query(UserAccount).count() == 1  # not a second account for the same person
    user = db_session.query(UserAccount).one()
    assert user.email == "Ann.Asker@Gmail.com" and user.full_name == "Ann" and user.email_verified is True
    assert db_session.query(UserSocialIdentity).one().user_id == user.id


def test_the_registered_password_still_works_after_a_google_sign_in_when_the_email_was_already_verified(client, db_session, monkeypatch):
    from app.crud.user import authenticate_user

    db_session.add(UserAccount(email="ivy@gmail.com", hashed_password=hash_password("Password123!"), full_name="Ivy", phone="", email_verified=True))
    db_session.flush()
    _sign_in(client, monkeypatch, {"sub": "g-12", "email": "ivy@gmail.com", "email_verified": True, "name": "Ivy"})
    assert authenticate_user(db_session, "ivy@gmail.com", "Password123!") is not None  # a verified owner keeps both ways in


def test_linking_to_an_unverified_registration_cancels_its_password_and_sessions(client, db_session, monkeypatch):
    """Anyone can register an address they do not own. When the real owner proves it through Google, the earlier password
    (set by whoever registered first) must stop working, and its sessions end."""
    from app.crud.user import authenticate_user

    squatter = UserAccount(email="victim@gmail.com", hashed_password=hash_password("SquatterPass1!"), full_name="Squatter", phone="", email_verified=False)
    db_session.add(squatter)
    db_session.flush()
    res, _ = _sign_in(client, monkeypatch, {"sub": "g-13", "email": "victim@gmail.com", "email_verified": True, "name": "Real Owner"})
    assert USER_COOKIE_NAME in res.headers["set-cookie"]
    db_session.refresh(squatter)
    assert authenticate_user(db_session, "victim@gmail.com", "SquatterPass1!") is None  # the squatter's password is dead
    assert squatter.sessions_revoked_at is not None and squatter.password_changed_at is not None and squatter.email_verified is True


def test_a_google_account_can_set_a_password_later_through_forgot_password(client, db_session, monkeypatch):
    _sign_in(client, monkeypatch, {"sub": "g-14", "email": "jo@gmail.com", "email_verified": True, "name": "Jo"})
    from app.crud.user import authenticate_user

    assert authenticate_user(db_session, "jo@gmail.com", "anything-at-all") is None  # no usable password until one is set
    assert db_session.query(UserAccount).filter_by(email="jo@gmail.com").one().email_verified is True


def test_registering_with_the_email_of_a_google_account_is_refused_so_there_is_one_account(client, db_session, monkeypatch):
    _sign_in(client, monkeypatch, {"sub": "g-15", "email": "kim@gmail.com", "email_verified": True, "name": "Kim"})
    res = client.post("/api/users/register", json={"email": "kim@gmail.com", "password": "Password123!", "full_name": "Kim", "phone": "+1 2125551234"})
    assert res.status_code == 409


# -- an account made through Google has no password until one is set (option 1) -----------------------------------------

def _google_user(client, db_session, monkeypatch, email="lee@gmail.com", sub="g-20"):
    _sign_in(client, monkeypatch, {"sub": sub, "email": email, "email_verified": True, "name": "Lee"})
    return db_session.query(UserAccount).filter_by(email=email).one()


def test_a_google_made_account_is_flagged_as_having_no_password(client, db_session, monkeypatch):
    assert _google_user(client, db_session, monkeypatch).has_password is False


def test_an_account_registered_with_a_password_keeps_the_flag_after_google_links_it(client, db_session, monkeypatch):
    db_session.add(UserAccount(email="mo@gmail.com", hashed_password=hash_password("Password123!"), full_name="Mo", phone="", email_verified=True))
    db_session.flush()
    _sign_in(client, monkeypatch, {"sub": "g-21", "email": "mo@gmail.com", "email_verified": True, "name": "Mo"})
    assert db_session.query(UserAccount).filter_by(email="mo@gmail.com").one().has_password is True


def test_the_flag_is_cleared_for_an_unverified_registration_whose_password_was_cancelled(client, db_session, monkeypatch):
    db_session.add(UserAccount(email="nat@gmail.com", hashed_password=hash_password("SquatterPass1!"), full_name="S", phone="", email_verified=False))
    db_session.flush()
    _sign_in(client, monkeypatch, {"sub": "g-22", "email": "nat@gmail.com", "email_verified": True, "name": "Nat"})
    assert db_session.query(UserAccount).filter_by(email="nat@gmail.com").one().has_password is False


def _password_message(res):
    detail = res.json().get("detail")
    return detail if isinstance(detail, dict) else {"message": detail}


def test_signing_in_with_a_password_to_a_google_account_says_to_use_google_or_set_a_password(client, db_session, monkeypatch):
    _google_user(client, db_session, monkeypatch, "pat@gmail.com", "g-23")
    res = client.post("/api/users/login", json={"email": "pat@gmail.com", "password": "whatever123"})
    assert res.status_code == 401 and "Continue with Google" in res.json()["detail"] and "Forgot password" in res.json()["detail"]
    other = client.post("/api/users/login", json={"email": "nobody@gmail.com", "password": "whatever123"})
    assert other.json()["detail"] == "Invalid email or password"  # an unknown email still gets the plain message


def test_the_places_that_ask_for_a_password_explain_how_to_set_one(client, db_session, monkeypatch):
    from tests.conftest import auth_user_cookie

    user = _google_user(client, db_session, monkeypatch, "quin@gmail.com", "g-24")
    ck = auth_user_cookie(user)
    for method, path, body in [
        ("post", "/api/users/step-up", {"password": "x"}),
        ("put", "/api/users/password", {"currentPassword": "x", "newPassword": "Password123!"}),
        ("post", "/api/users/email-change", {"newEmail": "other@gmail.com", "currentPassword": "x"}),
        ("post", "/api/users/account/close", {"password": "x", "reason": ""}),
    ]:
        res = client.request(method.upper(), path, json=body, cookies=ck)
        msg = _password_message(res)
        assert res.status_code == 400 and msg.get("code") == "NO_PASSWORD_SET", (path, res.status_code, res.text)
        assert "no password yet" in msg["message"] and "Forgot password" in msg["message"]


def test_setting_a_password_through_forgot_password_turns_the_flag_back_on_and_password_login_works(client, db_session, monkeypatch):
    from app.crud.user import authenticate_user, update_user_password

    user = _google_user(client, db_session, monkeypatch, "ray@gmail.com", "g-25")
    assert user.has_password is False
    update_user_password(db_session, user, "BrandNewPass1!")  # what the reset-link flow ends with
    db_session.refresh(user)
    assert user.has_password is True and authenticate_user(db_session, "ray@gmail.com", "BrandNewPass1!") is not None
    res = client.post("/api/users/login", json={"email": "ray@gmail.com", "password": "BrandNewPass1!"})
    assert res.status_code == 200 and res.json()["hasPassword"] is True


def test_the_profile_says_whether_a_password_is_set(client, db_session, monkeypatch):
    from tests.conftest import auth_user_cookie

    user = _google_user(client, db_session, monkeypatch, "sol@gmail.com", "g-26")
    me = client.get("/api/users/me", cookies=auth_user_cookie(user)).json()
    assert me["hasPassword"] is False


def test_production_checks_the_google_sign_in_settings():
    from cryptography.fernet import Fernet
    from pydantic import ValidationError

    from app.core.config import Settings

    base = dict(environment="production", jwt_secret="a" * 48, seed_admin_password="a-secure-password-123",
                cookie_secure=True, field_encryption_key=Fernet.generate_key().decode(), database_url="sqlite://",
                public_api_url="https://api.zoikorooms.com", frontend_url="https://app.zoikorooms.com")
    off = Settings(**base, google_oauth_client_id="", google_oauth_client_secret="")  # off is fine: the button says it is not set up
    assert off.google_oauth_client_id == ""
    ok = Settings(**base, google_oauth_client_id="id", google_oauth_client_secret="secret")
    assert ok.google_oauth_client_id == "id"
    with pytest.raises(ValidationError) as half:
        Settings(**base, google_oauth_client_id="id", google_oauth_client_secret="")
    assert "must both be set" in str(half.value)
    with pytest.raises(ValidationError) as local:
        Settings(**{**base, "public_api_url": "http://localhost:8000"}, google_oauth_client_id="id", google_oauth_client_secret="s")
    assert "PUBLIC_API_URL must be the public https" in str(local.value)
    with pytest.raises(ValidationError) as site:
        Settings(**{**base, "frontend_url": "http://app.zoikorooms.com"}, google_oauth_client_id="id", google_oauth_client_secret="s")
    assert "FRONTEND_URL must be the public https" in str(site.value)
