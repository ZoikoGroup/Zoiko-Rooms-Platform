"""Operator-only reconcile for a partner-feed source (ZR-EXT-API-001 SS9).

``POST /api/external-sources/{source_id}/reconcile`` -- compares the posted full feed with what
we hold. ``dry_run`` (the default) reports and writes nothing. Needs ``X-Operator-Token`` equal to
SOURCE_OPERATOR_TOKEN; with that unset the route is off. Not an admin decision route: it moves no
person's data and approves nothing.
"""

from __future__ import annotations

import hmac
import time
from collections import deque

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.services.source_reconcile import ReconcileRefused, reconcile

router = APIRouter(prefix="/api/external-sources", tags=["external-source-operator"])

# Operator-only and heavy: at most this many calls a minute from this process.
_MAX_PER_MINUTE = 6
_calls: deque[float] = deque()


class ReconcileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[dict] = Field(default_factory=list, max_length=50000)
    dry_run: bool = True


@router.post("/{source_id}/reconcile")
def reconcile_source(
    source_id: str, body: ReconcileBody, db: Session = Depends(get_db),
    x_operator_token: str | None = Header(default=None),
) -> dict:
    expected = settings.source_operator_token
    if not expected or not x_operator_token or not hmac.compare_digest(x_operator_token, expected):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "OPERATOR_TOKEN_REQUIRED")
    now = time.monotonic()
    while _calls and now - _calls[0] > 60:
        _calls.popleft()
    if len(_calls) >= _MAX_PER_MINUTE:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "RATE_LIMITED")
    _calls.append(now)
    try:
        report = reconcile(db, source_id=source_id, items=body.items, dry_run=body.dry_run)
    except ReconcileRefused as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, {"refused": exc.reasons})
    db.commit()
    return report
