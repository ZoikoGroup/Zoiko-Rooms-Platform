"""Phones that receive push alerts for the signed-in user (mobile app).

The app registers its push token (Expo app: an Expo token; Capacitor Android app: a
Firebase Cloud Messaging token) after the person turns alerts on, and
unregisters it when they sign out. A token moves to whoever registers it last, so a
shared phone never alerts the previous account."""

import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Response, status
from pydantic import Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.push_device import PushDevice
from app.models.user_account import UserAccount
from app.schemas.common import CamelModel

router = APIRouter(prefix="/api/users/push-devices", tags=["user-push-devices"])

_EXPO_TOKEN = re.compile(r"^Expo(nent)?PushToken\[[A-Za-z0-9_-]{10,200}\]$")
# Firebase registration tokens: long, URL-safe text with colons (e.g. "dQw4...:APA91b...").
_FCM_TOKEN = re.compile(r"^[A-Za-z0-9_:\-]{100,255}$")


class _Register(CamelModel):
    token: str = Field(max_length=255)
    platform: str = Field(default="", max_length=10)

    @field_validator("token")
    @classmethod
    def _push_token(cls, value: str) -> str:
        if not (_EXPO_TOKEN.match(value) or _FCM_TOKEN.match(value)):
            raise ValueError("Not a push token")
        return value

    @field_validator("platform")
    @classmethod
    def _platform(cls, value: str) -> str:
        return value if value in ("ios", "android", "") else ""


class _Unregister(CamelModel):
    token: str = Field(max_length=255)


@router.post("", status_code=status.HTTP_204_NO_CONTENT)
def register(payload: _Register, user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    device = db.scalar(select(PushDevice).where(PushDevice.token == payload.token))
    if device is None:
        db.add(PushDevice(user_id=user.id, token=payload.token, platform=payload.platform, created_at=now, last_seen_at=now))
    else:
        device.user_id = user.id  # same phone, now signed in as this person
        device.platform = payload.platform or device.platform
        device.last_seen_at = now
        device.disabled_at = None
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/unregister", status_code=status.HTTP_204_NO_CONTENT)
def unregister(payload: _Unregister, user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db)):
    device = db.scalar(select(PushDevice).where(PushDevice.token == payload.token, PushDevice.user_id == user.id))
    if device is not None:
        db.delete(device)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
