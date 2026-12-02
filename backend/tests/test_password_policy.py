"""BUG-005: a password somebody chooses must be strong. The server enforces it (the register form used to be the only
check, and the server accepted any password), with plain-language reasons the page can show."""

from __future__ import annotations

import pytest

from app.core.password_policy import problems, require_strong
from tests.conftest import _make_user, auth_user_cookie

STRONG = "Zr!Strong#2026"


def test_a_strong_password_passes():
    assert problems(STRONG) == []
    assert problems("Tr1cky&Horse-Battery") == []


@pytest.mark.parametrize("weak, needle", [
    ("sssssssss", "uppercase"),          # the BUG-005 example
    ("short1!A", None),                  # 8 characters is allowed
    ("Sh0rt!a", "at least 8"),
    ("alllowercase1!", "uppercase"),
    ("ALLUPPERCASE1!", "lowercase"),
    ("NoNumbersHere!", "number"),
    ("NoSymbols12345A", "symbol"),
    ("Passsssword1!", "repeating"),
    ("Password123!", "less common"),
    ("P@ssw0rd!", "less common"),
    ("Welcome2026#", "less common"),
    ("12345678", "less common"),
])
def test_each_rule_names_what_to_fix(weak, needle):
    found = problems(weak)
    if needle is None:
        assert found == [] or "at least 8" not in " ".join(found)
    else:
        assert any(needle in p for p in found), (weak, found)


def test_a_password_made_of_one_character_breaks_most_rules_at_once():
    found = problems("sssssssss")
    assert len(found) >= 4 and any("uppercase" in p for p in found) and any("number" in p for p in found)


def test_it_may_not_contain_the_persons_email_name_or_own_name():
    assert any("name or email" in p for p in problems("Shreyas366#Strong", email="shreyasa366@gmail.com", name="Shreyas A"))
    assert any("name or email" in p for p in problems("Anilkumar#2026x", email="a@b.test", name="Anilkumar Nakuluri"))
    assert problems("Zr!Strong#2026", email="shreyasa366@gmail.com", name="Shreyas A") == []
    # short names and e-mail names are not matched (they would hit ordinary words)
    assert problems("Zr!Strong#2026", email="al@b.test", name="Al B") == []


def test_over_the_hashing_limit_is_refused():
    assert any("no more than 72" in p for p in problems("Aa1!" + "x" * 80))


def test_require_strong_raises_a_400_with_the_list():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as e:
        require_strong("sssssssss")
    assert e.value.status_code == 400 and e.value.detail["code"] == "WEAK_PASSWORD"
    assert "Choose a stronger password" in e.value.detail["message"] and e.value.detail["problems"]


# -- the endpoints -------------------------------------------------------------------------------------------------

def test_registering_with_a_weak_password_is_refused_and_creates_nothing(client, db_session):
    res = client.post("/api/users/register", json={"email": "shreyasa366@gmail.com", "password": "sssssssss", "fullName": "Shreyas A", "phone": "9019863622"})
    assert res.status_code == 400 and res.json()["detail"]["code"] == "WEAK_PASSWORD"
    assert "uppercase" in res.json()["detail"]["message"]
    from app.models.user_account import UserAccount

    assert db_session.query(UserAccount).filter_by(email="shreyasa366@gmail.com").count() == 0


def test_registering_with_a_strong_password_works(client):
    res = client.post("/api/users/register", json={"email": "strong-reg@test.com", "password": STRONG, "fullName": "Someone New", "phone": ""})
    assert res.status_code == 201, res.text


def test_a_password_with_the_persons_email_name_is_refused_at_registration(client):
    res = client.post("/api/users/register", json={"email": "shreyasa366@gmail.com", "password": "Shreyasa#366-OK", "fullName": "Shreyas A", "phone": ""})
    assert res.status_code == 400 and "name or email" in res.json()["detail"]["message"]


def test_changing_to_a_weak_password_is_refused_and_the_old_one_still_works(client, db_session):
    from app.crud.user import authenticate_user

    user = _make_user(db_session, email="chpw-weak@test.com")
    db_session.commit()
    res = client.put("/api/users/password", json={"currentPassword": "password123", "newPassword": "aaaaaaaa"}, cookies=auth_user_cookie(user))
    assert res.status_code == 400 and res.json()["detail"]["code"] == "WEAK_PASSWORD"
    assert authenticate_user(db_session, "chpw-weak@test.com", "password123") is not None


def test_resetting_to_a_weak_password_is_refused(client, db_session):
    from app.crud.password_reset import create_reset_token

    user = _make_user(db_session, email="reset-weak@test.com")
    db_session.commit()
    token = create_reset_token(db_session, user)
    res = client.post("/api/users/reset-password", json={"token": token, "newPassword": "password"})
    assert res.status_code == 400 and res.json()["detail"]["code"] == "WEAK_PASSWORD"
    ok = client.post("/api/users/reset-password", json={"token": token, "newPassword": STRONG})
    assert ok.status_code == 200, ok.text  # the refused try did not use up the link


def test_an_existing_weak_password_can_still_sign_in(client, db_session):
    _make_user(db_session, email="old-weak@test.com")  # created with "password123", before the rule
    db_session.commit()
    assert client.post("/api/users/login", json={"email": "old-weak@test.com", "password": "password123"}).status_code == 200
