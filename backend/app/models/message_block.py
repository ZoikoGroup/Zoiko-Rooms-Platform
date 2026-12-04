from datetime import datetime, timezone

from sqlalchemy import DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MessageBlock(Base):
    """One side of a rental conversation has blocked the other (App Store 1.2 / Google
    Play user-generated content rules). Keys identify a person across applications, so a
    new application cannot get around a block:
    - host side:   "party:<listing party id>"
    - renter side: "user:<user account id>" (or "guest:<guest id>" for a guest with no account)
    While a block exists in either direction, neither side can send new messages.
    Earlier messages stay, so they can still be reported."""

    __tablename__ = "message_blocks"
    __table_args__ = (UniqueConstraint("blocker_key", "blocked_key", name="uq_message_blocks_pair"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    blocker_key: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    blocked_key: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
