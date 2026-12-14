from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import field_validator

from app.schemas.common import CamelModel


class NotificationRead(CamelModel):
    id: int
    title: str
    message: str
    notification_type: str
    related_entity_type: str
    related_entity_id: str
    category: str
    priority: str
    is_read: bool
    created_at: datetime
    read_at: datetime | None
    # The rental application an application/offer/agreement notice is about, so the
    # apps can open it directly (crud/notification_links.py). None for anything else.
    application_id: int | None = None


class UnreadCountRead(CamelModel):
    count: int


class NotificationPreferenceUpdate(CamelModel):
    """Section 11 gap: opted_out_categories is filtered against
    NOTIFICATION_OPTABLE_CATEGORIES server-side (crud/notification.py:
    update_preference) -- DISPUTES_AND_SAFETY can never be silenced.
    quiet_hours_start_minute/end_minute are minutes-since-midnight (0-1439)
    in time_zone (an IANA name such as "Asia/Kolkata"); without a time zone
    they are UTC, as before. Quiet hours hold back phone push alerts only
    (services/push.py). time_zone is changed only when it is sent."""

    opted_out_categories: list[str] = []
    quiet_hours_enabled: bool = False
    quiet_hours_start_minute: int = 1320
    quiet_hours_end_minute: int = 420
    time_zone: str | None = None

    @field_validator("time_zone")
    @classmethod
    def _known_zone(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown time zone")
        return value


class NotificationPreferenceRead(CamelModel):
    opted_out_categories: list[str]
    quiet_hours_enabled: bool
    quiet_hours_start_minute: int
    quiet_hours_end_minute: int
    time_zone: str | None = None
