"""Saved rooms ("hearts") for the signed-in user, shared by the website and the mobile app.

Saving only works on a room the public can see (published). A saved room that later
stops being available stays in the list with available=false, so the person sees what
happened instead of it silently disappearing."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.crud.listing import get_listing, is_listing_available, to_public_listing_read
from app.models.saved_listing import SavedListing
from app.models.user_account import UserAccount
from app.schemas.common import CamelModel
from app.schemas.listing import PublicListingRead

router = APIRouter(prefix="/api/users/saved-listings", tags=["user-saved-listings"])

MAX_SAVED = 500


class SavedListingRead(CamelModel):
    listing_id: str
    saved_at: datetime
    available: bool
    listing: PublicListingRead | None


@router.get("", response_model=list[SavedListingRead])
def list_saved(user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(SavedListing).where(SavedListing.user_id == user.id).order_by(SavedListing.created_at.desc())).all()
    out = []
    for row in rows:
        listing = get_listing(db, row.listing_id)
        available = listing is not None and is_listing_available(db, listing)
        out.append(SavedListingRead(
            listing_id=row.listing_id, saved_at=row.created_at, available=available,
            # Only public details, and only while the room is public.
            listing=to_public_listing_read(listing) if available else None,
        ))
    return out


@router.get("/ids", response_model=list[str])
def saved_ids(user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db)):
    """Just the ids, for drawing filled hearts on search results."""
    return list(db.scalars(select(SavedListing.listing_id).where(SavedListing.user_id == user.id)))


@router.put("/{listing_id}", status_code=status.HTTP_204_NO_CONTENT)
def save(listing_id: str, user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db)):
    listing = get_listing(db, listing_id)
    if listing is None or listing.state != "PUBLISHED":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Room not found")
    existing = db.scalar(select(SavedListing).where(SavedListing.user_id == user.id, SavedListing.listing_id == listing_id))
    if existing is None:
        count = db.query(SavedListing).filter(SavedListing.user_id == user.id).count()
        if count >= MAX_SAVED:
            raise HTTPException(status.HTTP_409_CONFLICT, f"You can save up to {MAX_SAVED} rooms. Remove some first.")
        try:
            db.add(SavedListing(user_id=user.id, listing_id=listing_id))
            db.commit()
        except IntegrityError:  # saved twice at the same moment: already saved is the goal
            db.rollback()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{listing_id}", status_code=status.HTTP_204_NO_CONTENT)
def unsave(listing_id: str, user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(SavedListing).where(SavedListing.user_id == user.id, SavedListing.listing_id == listing_id))
    if row is not None:
        db.delete(row)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
