"""Phone push through Firebase Cloud Messaging for the Capacitor Android app."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.push_device import PushDevice
from app.services import push
from tests.conftest import _make_user, auth_user_cookie

FCM = "dQw4w9WgXcQ:APA91bH" + "x" * 140
EXPO = "ExponentPushToken[abcdefghijklmnop]"


class _NoClose:
    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        return getattr(self._db, name)

    def close(self):
        pass


def _pending(user_id: int) -> list[dict]:
    return [{
        "user_id": user_id, "category": "APPLICATIONS", "title": "New application", "body": "Asha applied for your room",
        "data": {"notificationId": 42, "notificationType": "application.submitted", "relatedEntityType": "", "relatedEntityId": ""},
    }]


def test_the_app_can_register_a_firebase_token(client, db_session: Session):
    user = _make_user(db_session, email="fcm-reg@test.com")
    db_session.commit()
    res = client.post("/api/users/push-devices", json={"token": FCM, "platform": "android"}, cookies=auth_user_cookie(user))
    assert res.status_code == 204
    assert db_session.query(PushDevice).filter_by(token=FCM).one().platform == "android"
    assert client.post("/api/users/push-devices", json={"token": "short:bad"}, cookies=auth_user_cookie(user)).status_code == 422


def test_firebase_messages_are_high_priority_data_messages_with_the_page_to_open():
    payload = push.fcm_payload({"to": FCM, "title": "T", "body": "B", "data": {"notificationId": 42, "x": None}})
    msg = payload["message"]
    assert msg["token"] == FCM and msg["android"]["priority"] == "HIGH"
    assert msg["data"] == {"notificationId": "42", "path": "/account/open-notification/42", "title": "T", "body": "B"}
    assert "notification" not in msg  # data-only: the app shows it the same way open or closed


def test_each_phone_gets_its_own_service_and_dead_firebase_tokens_are_disabled(db_session: Session, monkeypatch):
    user = _make_user(db_session, email="fcm-both@test.com")
    db_session.add_all([PushDevice(user_id=user.id, token=FCM), PushDevice(user_id=user.id, token=EXPO)])
    db_session.commit()
    monkeypatch.setattr(settings, "push_provider", "both")
    to_expo, to_fcm = [], []
    monkeypatch.setattr(push, "_post", lambda ms: to_expo.extend(ms) or [{"status": "ok"} for _ in ms])
    monkeypatch.setattr(push, "_post_fcm", lambda ms: to_fcm.extend(ms) or [FCM])
    assert push.dispatch(_pending(user.id), session_factory=lambda: _NoClose(db_session)) == 2
    assert [m["to"] for m in to_expo] == [EXPO] and [m["to"] for m in to_fcm] == [FCM]
    db_session.expire_all()
    assert db_session.query(PushDevice).filter_by(token=FCM).one().disabled_at is not None
    assert db_session.query(PushDevice).filter_by(token=EXPO).one().disabled_at is None


def test_fcm_only_never_sends_to_expo(db_session: Session, monkeypatch):
    user = _make_user(db_session, email="fcm-only@test.com")
    db_session.add(PushDevice(user_id=user.id, token=EXPO))
    db_session.commit()
    monkeypatch.setattr(settings, "push_provider", "fcm")
    monkeypatch.setattr(push, "_post", lambda ms: (_ for _ in ()).throw(AssertionError("sent to Expo")))
    monkeypatch.setattr(push, "_post_fcm", lambda ms: [])
    assert push.dispatch(_pending(user.id), session_factory=lambda: _NoClose(db_session)) == 0


def test_the_service_account_signs_a_google_token_request(monkeypatch):
    import json as _json

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from jose import jwt

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    sa = {"client_email": "push@test.iam.gserviceaccount.com", "private_key": pem, "private_key_id": "k1",
          "token_uri": "https://oauth2.googleapis.com/token"}
    monkeypatch.setattr(settings, "fcm_service_account", _json.dumps(sa))
    push._fcm_token.update(value="", expires=0.0)
    seen = {}

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"access_token": "ya29.test", "expires_in": 3600}

    def fake_post(url, data, timeout):
        seen["url"], seen["data"] = url, data
        return _Resp()

    monkeypatch.setattr(push.httpx, "post", fake_post)
    assert push._fcm_access_token() == "ya29.test"
    assert push._fcm_access_token() == "ya29.test"  # cached: no second request needed
    assert seen["url"] == sa["token_uri"]
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    claims = jwt.decode(seen["data"]["assertion"], public, algorithms=["RS256"], audience=sa["token_uri"])
    assert claims["iss"] == sa["client_email"] and claims["scope"] == push.FCM_SCOPE
    push._fcm_token.update(value="", expires=0.0)
