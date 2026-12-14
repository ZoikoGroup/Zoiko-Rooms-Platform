"""Database cache of the rooms a source API returned for a city.

A search that already fetched Dallas from RentCast leaves its rooms here; a later search for Dallas reads
them instead of spending another request, until they expire (``settings.external_listing_cache_days``).
Each reused room carries ``fetched_at`` so its card says when it was really last checked, never "now".

The room is stored whole but encrypted, including the private owner, contact and address fields that the
invitation flow needs later. Nothing here records who searched. Any failure falls back to a normal live
search: the cache can make a search cheaper, never wrong or broken.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.field_encryption import decrypt_text, encrypt_text
from app.models.external_search import ExternalListingCache
from app.services.external_providers import ExternalCandidate

logger = logging.getLogger(__name__)

MARKER = ""  # external_id of the row that records "this city was fetched at ..."
_FIELDS = {f.name for f in dataclasses.fields(ExternalCandidate)}


def city_key(city: str) -> str:
    return " ".join(city.strip().lower().split())[:120]


@contextmanager
def session_scope() -> Iterator[Session | None]:
    """A short database session, or None when the cache is switched off. Tests replace this."""
    if settings.external_listing_cache_days <= 0:
        yield None
        return
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def load(db: Session, source_id: str, city: str, limit: int, now: datetime | None = None) -> list[ExternalCandidate] | None:
    """The rooms for this source and city, or None when there is no unexpired copy (a miss)."""
    now = now or datetime.now(timezone.utc)
    rows = db.scalars(
        select(ExternalListingCache).where(
            ExternalListingCache.source_id == source_id,
            ExternalListingCache.city_key == city_key(city),
            ExternalListingCache.expires_at > now,
        )
    ).all()
    if not any(r.external_id == MARKER for r in rows):
        return None
    out: list[ExternalCandidate] = []
    for row in rows:
        if row.external_id == MARKER or not row.payload_encrypted:
            continue
        data = {k: v for k, v in json.loads(decrypt_text(row.payload_encrypted)).items() if k in _FIELDS}
        data["image_urls"] = tuple(data.get("image_urls") or ())
        data["fetched_at"] = row.fetched_at.isoformat()
        out.append(ExternalCandidate(**data))
    return out[:limit]


def save(
    db: Session, source_id: str, city: str, candidates: list[ExternalCandidate], now: datetime | None = None
) -> None:
    """Replace the stored rooms for this source and city, and purge anything already expired."""
    now = now or datetime.now(timezone.utc)
    expires = now + timedelta(days=settings.external_listing_cache_days)
    key = city_key(city)
    db.execute(delete(ExternalListingCache).where(ExternalListingCache.expires_at <= now))
    db.execute(
        delete(ExternalListingCache).where(
            ExternalListingCache.source_id == source_id, ExternalListingCache.city_key == key
        )
    )
    db.add(ExternalListingCache(source_id=source_id, city_key=key, external_id=MARKER, fetched_at=now, expires_at=expires))
    seen: set[str] = set()
    for cand in candidates:
        if cand.external_id in seen:
            continue
        seen.add(cand.external_id)
        payload = {k: v for k, v in dataclasses.asdict(cand).items() if k != "fetched_at"}
        db.add(
            ExternalListingCache(
                source_id=source_id, city_key=key, external_id=cand.external_id[:200],
                payload_encrypted=encrypt_text(json.dumps(payload)), fetched_at=now, expires_at=expires,
            )
        )
    from app.services.external_evidence import record_observations

    record_observations(db, source_id, candidates, now)  # immutable audit of what the source returned
    db.commit()


def reuse(source_id: str, city: str, limit: int) -> list[ExternalCandidate] | None:
    """Stored rooms for a search, or None. Never raises."""
    try:
        with session_scope() as db:
            return None if db is None else load(db, source_id, city, limit)
    except Exception:  # noqa: BLE001 - a broken cache must not break search
        logger.warning("listing cache read failed for %s", source_id, exc_info=True)
        return None


def remember(source_id: str, city: str, candidates: list[ExternalCandidate]) -> None:
    """Store what a live fetch returned. Never raises."""
    try:
        with session_scope() as db:
            if db is not None:
                save(db, source_id, city, candidates)
    except Exception:  # noqa: BLE001
        logger.warning("listing cache write failed for %s", source_id, exc_info=True)
