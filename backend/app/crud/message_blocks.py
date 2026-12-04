"""Blocking between the two sides of a rental conversation (see models/message_block.py)."""

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crud.party import party_id_for_listing
from app.models.guest import Guest
from app.models.leasing import Application
from app.models.message_block import MessageBlock


def host_key(application: Application) -> str:
    return f"party:{party_id_for_listing(application.listing)}"


def renter_key(guest: Guest) -> str:
    return f"user:{guest.user_account_id}" if guest.user_account_id else f"guest:{guest.id}"


def keys_for(application: Application, guest: Guest, viewer_role: str) -> tuple[str, str]:
    """(me, them) for the viewer's side of the thread."""
    host, renter = host_key(application), renter_key(guest)
    return (host, renter) if viewer_role == "HOST" else (renter, host)


def status_for(db: Session, me: str, them: str) -> dict:
    rows = db.scalars(select(MessageBlock).where(or_(
        and_(MessageBlock.blocker_key == me, MessageBlock.blocked_key == them),
        and_(MessageBlock.blocker_key == them, MessageBlock.blocked_key == me),
    ))).all()
    return {"blockedByMe": any(r.blocker_key == me for r in rows), "blockedByThem": any(r.blocker_key == them for r in rows)}


def block(db: Session, me: str, them: str) -> dict:
    exists = db.scalar(select(MessageBlock).where(MessageBlock.blocker_key == me, MessageBlock.blocked_key == them))
    if exists is None:
        try:
            db.add(MessageBlock(blocker_key=me, blocked_key=them))
            db.commit()
        except IntegrityError:
            db.rollback()
    return status_for(db, me, them)


def unblock(db: Session, me: str, them: str) -> dict:
    row = db.scalar(select(MessageBlock).where(MessageBlock.blocker_key == me, MessageBlock.blocked_key == them))
    if row is not None:
        db.delete(row)
        db.commit()
    return status_for(db, me, them)


def ensure_can_message(db: Session, application: Application, guest: Guest, sender_role: str) -> None:
    me, them = keys_for(application, guest, sender_role)
    s = status_for(db, me, them)
    if s["blockedByMe"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, {"message": "You blocked this person. Unblock them to send messages.", "code": "BLOCKED_BY_YOU"})
    if s["blockedByThem"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, {"message": "You can't send messages in this conversation.", "code": "BLOCKED"})
