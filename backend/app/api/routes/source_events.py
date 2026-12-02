"""Signed source change events (ZR-EXT-API-001 SS9: ``source.listing.changed`` /
``source.listing.removed``).

``POST /api/public/external-sources/{source_id}/events`` -- called by a registered
source, authenticated only by an HMAC signature made with that source's own secret.
A bad or unconfigured signature is rejected without saying which.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.correlation import get_correlation_id
from app.db.session import get_db
from app.services.esign_webhook import WebhookRejected
from app.services.external_events import emit
from app.services.source_events import REMOVED, apply_event, load_source, verify_signature

router = APIRouter(prefix="/api/public/external-sources", tags=["external-source-events"])


@router.post("/{source_id}/events")
async def source_event(source_id: str, request: Request, db: Session = Depends(get_db)) -> dict[str, str]:
    body = await request.body()
    src = load_source(db, source_id)
    try:
        verify_signature(src, request.headers.get("x-zoiko-signature"), body)
        with db.begin_nested():  # a rejected event undoes only its own partial writes
            outcome = apply_event(db, src, body)
    except WebhookRejected as exc:
        emit(db, "source_access_denied", trace_id=get_correlation_id(request), market=None, actor="system",
             resource_type="external_source", resource_id=source_id[:100], detail=f"reason={exc.reason};channel=source_event")
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, exc.reason)
    if outcome == "applied" and b'"' + REMOVED.encode() + b'"' in body:
        emit(db, "source_takedown_completed", trace_id=get_correlation_id(request), market=None, actor="system",
             resource_type="external_source", resource_id=source_id[:100], detail="cause=source_removed_listing")
    db.commit()
    return {"status": "accepted", "result": outcome}
