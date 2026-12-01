"""Which rental application a notification is about, so the apps can open it directly.

Offer and agreement notifications name the offer or agreement, not the application
the renter and host see them on. Ids may carry a suffix ("12:5"), as elsewhere."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.leasing import Agreement, Offer


def _leading_int(value: str) -> int | None:
    head = (value or "").split(":", 1)[0]
    return int(head) if head.isdigit() else None


def application_id_for(db: Session, entity_type: str, entity_id: str) -> int | None:
    n = _leading_int(entity_id)
    if n is None:
        return None
    if entity_type == "application":
        return n
    if entity_type == "offer":
        return db.scalar(select(Offer.application_id).where(Offer.id == n))
    if entity_type == "agreement":
        return db.scalar(select(Offer.application_id).join(Agreement, Agreement.offer_id == Offer.id).where(Agreement.id == n))
    return None


def application_ids_for(db: Session, refs: list[tuple[str, str]]) -> dict[tuple[str, str], int | None]:
    """Batch form for notification lists (two queries, not one per row)."""
    offers = {_leading_int(i) for t, i in refs if t == "offer"} - {None}
    agreements = {_leading_int(i) for t, i in refs if t == "agreement"} - {None}
    offer_app = dict(db.execute(select(Offer.id, Offer.application_id).where(Offer.id.in_(offers))).all()) if offers else {}
    agreement_app = dict(db.execute(
        select(Agreement.id, Offer.application_id).join(Offer, Agreement.offer_id == Offer.id).where(Agreement.id.in_(agreements))
    ).all()) if agreements else {}
    out: dict[tuple[str, str], int | None] = {}
    for t, i in refs:
        n = _leading_int(i)
        out[(t, i)] = (
            n if t == "application" else offer_app.get(n) if t == "offer" else agreement_app.get(n) if t == "agreement" else None
        )
    return out
