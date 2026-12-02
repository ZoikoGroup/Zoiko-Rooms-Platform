"""Location evidence for external candidates (ZR-EXT-DQ-001 SS4.1, SS7.1; ZR-EXT-GATE-003 G03, C18, C19).

Insert-only. A geocode is a claim, not proof a room exists, so each piece of evidence is its own row and the
exact (private) point is kept encrypted, apart from the approximate location the public sees.
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ExternalLocationEvidence(Base):
    __tablename__ = "external_location_evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("external_opportunities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # GEOCODE_EXACT | GEOCODE_FUZZY | LISTING_AUTHORITY_DOCUMENT | AUTHENTICATED_VIEWING | GEOTAGGED_CAPTURE | PROVIDER_ROOM_LINK
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    result: Mapped[str] = mapped_column(String(14), nullable=False)  # PASS | FAIL | CONFLICT | INCONCLUSIVE
    precision: Mapped[str | None] = mapped_column(String(14), nullable=True)
    reasons: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    private_location_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)  # "lat,lon" of the verified point
    evidence_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)  # hash of the supplied artifact reference
    provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(120), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, index=True)
