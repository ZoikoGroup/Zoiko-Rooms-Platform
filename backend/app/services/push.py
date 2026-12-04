"""Phone push alerts for the mobile apps, through Expo's push service (Expo app) and
Firebase Cloud Messaging (Capacitor Android app).

Every in-app notification created for a USER (crud/notification._create) is also queued
here. Nothing is sent until the database transaction that created it commits: a business
change that rolls back never produces a phone alert. Sending happens on a background
thread so a slow push service never slows the request that caused it.

Rules:
- PUSH_PROVIDER "expo", "fcm" or "both" turns sending on; the default "off" sends
  nothing (development, tests). Each phone's token says which service delivers to it.
- Quiet hours (NotificationPreference, in the user's own time zone) hold back the phone
  alert only. The in-app notification is always created, so nothing is lost, and
  DISPUTES_AND_SAFETY alerts are never held back.
- Payloads carry the title, the short message and ids to open the right screen. No
  documents, amounts beyond what the message already says, or contact details.
- A token Expo reports as DeviceNotRegistered, or Firebase as UNREGISTERED / not found,
  is disabled.
- Firebase messages are high-priority data messages (title, body, path), so the app shows
  them the same way whether it is open, in the background or closed.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core.config import settings

logger = logging.getLogger(__name__)

EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
_PENDING_KEY = "zr_pending_push"
_ALWAYS_SEND_CATEGORIES = ("DISPUTES_AND_SAFETY",)


def _provider() -> str:
    return (settings.push_provider or "off").strip().lower()


def enabled() -> bool:
    return _provider() in ("expo", "fcm", "both")


def is_expo_token(token: str) -> bool:
    return token.startswith("ExponentPushToken[") or token.startswith("ExpoPushToken[")


def queue_for_notification(db: Session, notification) -> None:
    """Called right after a user notification row is flushed."""
    if not enabled() or notification.recipient_type != "user" or not notification.recipient_user_id:
        return
    db.info.setdefault(_PENDING_KEY, []).append({
        "user_id": notification.recipient_user_id,
        "category": notification.category,
        "title": notification.title,
        "body": notification.message,
        "data": {
            "notificationId": notification.id,
            "notificationType": notification.notification_type,
            "relatedEntityType": notification.related_entity_type,
            "relatedEntityId": notification.related_entity_id,
        },
    })


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    pending = session.info.pop(_PENDING_KEY, None)
    if pending:
        threading.Thread(target=dispatch, args=(pending,), name="push-dispatch", daemon=True).start()


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(_PENDING_KEY, None)


# -- sending -------------------------------------------------------------------

def in_quiet_hours(pref, now: datetime | None = None) -> bool:
    """True when `now` falls in the preference's quiet window, in its time zone
    (UTC when none is set). A window that wraps midnight has start > end."""
    if pref is None or not pref.quiet_hours_enabled:
        return False
    now = now or datetime.now(timezone.utc)
    try:
        zone = ZoneInfo(pref.time_zone) if pref.time_zone else timezone.utc
    except ZoneInfoNotFoundError:
        zone = timezone.utc
    local = now.astimezone(zone)
    minute = local.hour * 60 + local.minute
    start, end = pref.quiet_hours_start_minute, pref.quiet_hours_end_minute
    if start == end:
        return False
    return start <= minute < end if start < end else (minute >= start or minute < end)


def build_messages(db: Session, pending: list[dict], now: datetime | None = None) -> list[dict]:
    """Expo push messages for the queued notifications, after quiet hours and device lookup."""
    from app.crud.notification_links import application_id_for
    from app.models.notification_preference import NotificationPreference
    from app.models.push_device import PushDevice

    messages: list[dict] = []
    for item in pending:
        if item["category"] not in _ALWAYS_SEND_CATEGORIES:
            pref = db.scalar(select(NotificationPreference).where(NotificationPreference.recipient_key == f"user:{item['user_id']}"))
            if in_quiet_hours(pref, now):
                continue
        tokens = db.scalars(select(PushDevice.token).where(PushDevice.user_id == item["user_id"], PushDevice.disabled_at.is_(None))).all()
        if not tokens:
            continue
        data = dict(item["data"])
        app_id = application_id_for(db, data["relatedEntityType"], data["relatedEntityId"])
        if app_id is not None:
            data["applicationId"] = app_id
        for token in tokens:
            messages.append({
                "to": token, "title": item["title"][:120], "body": item["body"][:240], "data": data,
                "sound": "default", "channelId": "default",
            })
    return messages


def _post(messages: list[dict]) -> list[dict]:
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if settings.expo_push_access_token:
        headers["Authorization"] = f"Bearer {settings.expo_push_access_token}"
    tickets: list[dict] = []
    for i in range(0, len(messages), 100):  # Expo accepts up to 100 per request
        r = httpx.post(EXPO_PUSH_URL, json=messages[i:i + 100], headers=headers, timeout=10)
        r.raise_for_status()
        tickets.extend(r.json().get("data", []))
    return tickets


# ------------------------------------------------------------------ Firebase (FCM)

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_fcm_token: dict = {"value": "", "expires": 0.0}
_fcm_lock = threading.Lock()


def _service_account() -> dict:
    raw = (settings.fcm_service_account or "").strip()
    if not raw:
        raise RuntimeError("FCM_SERVICE_ACCOUNT is not set")
    if raw.startswith("{"):
        return json.loads(raw)
    with open(raw, encoding="utf-8") as fh:
        return json.load(fh)


def _fcm_access_token() -> str:
    """OAuth2 access token for FCM from the service account (signed JWT grant), cached."""
    from jose import jwt  # python-jose[cryptography], already a dependency

    with _fcm_lock:
        if _fcm_token["value"] and _fcm_token["expires"] - 60 > time.time():
            return _fcm_token["value"]
        sa = _service_account()
        now = int(time.time())
        assertion = jwt.encode(
            {"iss": sa["client_email"], "scope": FCM_SCOPE, "aud": sa["token_uri"], "iat": now, "exp": now + 3600},
            sa["private_key"],
            algorithm="RS256",
            headers={"kid": sa.get("private_key_id", "")},
        )
        r = httpx.post(sa["token_uri"], data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion}, timeout=10)
        r.raise_for_status()
        body = r.json()
        _fcm_token["value"] = body["access_token"]
        _fcm_token["expires"] = now + int(body.get("expires_in", 3600))
        return _fcm_token["value"]


def fcm_payload(message: dict) -> dict:
    """One FCM v1 message: a high-priority data message the app turns into a notification."""
    data = {k: str(v) for k, v in (message.get("data") or {}).items() if v is not None}
    # The app opens this page when the notification is tapped; the website forwards it to
    # the right screen with the same rules as its notification bell.
    if data.get("notificationId"):
        data["path"] = f"/account/open-notification/{data['notificationId']}"
    data["title"] = message["title"]
    data["body"] = message["body"]
    return {"message": {"token": message["to"], "data": data, "android": {"priority": "HIGH"}}}


def _post_fcm(messages: list[dict]) -> list[str]:
    """Sends to Firebase. Returns the tokens Firebase says are no longer valid."""
    project = (settings.fcm_project_id or "").strip()
    if not project:
        raise RuntimeError("FCM_PROJECT_ID is not set")
    url = f"https://fcm.googleapis.com/v1/projects/{project}/messages:send"
    headers = {"Authorization": f"Bearer {_fcm_access_token()}", "Content-Type": "application/json"}
    dead: list[str] = []
    with httpx.Client(timeout=10) as client:
        for m in messages:
            r = client.post(url, json=fcm_payload(m), headers=headers)
            if r.status_code in (404, 400):
                detail = r.text
                if r.status_code == 404 or "UNREGISTERED" in detail or "registration-token-not-registered" in detail:
                    dead.append(m["to"])
                    continue
            if r.status_code >= 400:
                logger.warning("push: FCM refused a message (%s)", r.status_code)
    return dead


def dispatch(pending: list[dict], *, session_factory=None, now: datetime | None = None) -> int:
    """Sends the queued alerts. Never raises. Returns how many messages were sent."""
    from app.models.push_device import PushDevice

    if session_factory is None:
        from app.db.session import SessionLocal as session_factory  # noqa: N813
    db = session_factory()
    try:
        messages = build_messages(db, pending, now)
        if not messages:
            return 0
        provider = _provider()
        # Expo tokens go to Expo unless only Firebase is configured; Firebase tokens to FCM.
        expo = [m for m in messages if is_expo_token(m["to"])] if provider != "fcm" else []
        fcm = [m for m in messages if not is_expo_token(m["to"])] if provider in ("fcm", "both") else []
        dead: list[str] = []
        if expo:
            tickets = _post(expo)
            dead += [m["to"] for m, t in zip(expo, tickets)
                     if t.get("status") == "error" and (t.get("details") or {}).get("error") == "DeviceNotRegistered"]
        if fcm:
            dead += _post_fcm(fcm)
        messages = expo + fcm
        if dead:
            stamp = datetime.now(timezone.utc)
            for device in db.scalars(select(PushDevice).where(PushDevice.token.in_(dead))):
                device.disabled_at = stamp
            db.commit()
        return len(messages)
    except Exception:
        logger.exception("push: could not send %d queued alert(s)", len(pending))
        return 0
    finally:
        db.close()
