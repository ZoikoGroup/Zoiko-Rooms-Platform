"""Refund requests, discount codes, waivers and reconciliation for the Listing Fee."""

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_super_admin
from app.core.correlation import get_correlation_id
from app.crud import listing_fee_controls as controls_crud
from app.db.session import get_db
from app.models.admin_user import AdminUser
from app.models.listing_fee import ListingFeePromotion, ListingFeeRefundRequest, ListingFeeWaiver
from app.models.user_account import UserAccount
from app.schemas.listing_fee import (
    ListingFeePromotionCreate,
    ListingFeePromotionRead,
    ListingFeeReconciliationFinding,
    ListingFeeRefundRequestCreate,
    ListingFeeRefundRequestDecision,
    ListingFeeRefundRequestRead,
    ListingFeeWaiverRead,
)

router = APIRouter(prefix="/api/users/listing-fees", tags=["user-listing-fees"])
admin_router = APIRouter(
    prefix="/api/finance/listing-fees", tags=["finance-listing-fees"], dependencies=[Depends(require_super_admin)],
)


@router.post(
    "/payments/{payment_id}/refund-requests", response_model=ListingFeeRefundRequestRead,
    status_code=status.HTTP_201_CREATED,
)
def post_refund_request(
    payment_id: int, payload: ListingFeeRefundRequestCreate,
    user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db),
):
    from app.api.routes.listing_fees import _assert_own_payment

    payment = _assert_own_payment(db, payment_id, user)
    return controls_crud.request_host_refund(db, payment, payload.reason)


@admin_router.get("/refund-requests", response_model=list[ListingFeeRefundRequestRead])
def get_refund_requests(db: Session = Depends(get_db)):
    return db.scalars(select(ListingFeeRefundRequest).order_by(ListingFeeRefundRequest.id.desc()).limit(100)).all()


@admin_router.post("/refund-requests/{request_id}/decide", response_model=ListingFeeRefundRequestRead)
def post_decide_refund_request(
    request_id: int, payload: ListingFeeRefundRequestDecision, request: Request,
    admin: AdminUser = Depends(require_super_admin), db: Session = Depends(get_db),
):
    return controls_crud.decide_refund_request(
        db, admin, request_id, approve=payload.approve, note=payload.note,
        correlation_id=get_correlation_id(request),
    )


@admin_router.get("/promotions", response_model=list[ListingFeePromotionRead])
def get_promotions(db: Session = Depends(get_db)):
    return db.scalars(select(ListingFeePromotion).order_by(ListingFeePromotion.id.desc())).all()


@admin_router.post("/promotions", response_model=ListingFeePromotionRead, status_code=status.HTTP_201_CREATED)
def post_promotion(
    payload: ListingFeePromotionCreate, admin: AdminUser = Depends(require_super_admin), db: Session = Depends(get_db),
):
    return controls_crud.create_promotion(db, admin, payload.model_dump())


@admin_router.post("/promotions/{promotion_id}/deactivate", response_model=ListingFeePromotionRead)
def post_deactivate_promotion(
    promotion_id: int, admin: AdminUser = Depends(require_super_admin), db: Session = Depends(get_db),
):
    return controls_crud.deactivate_promotion(db, admin, promotion_id)


@admin_router.get("/waivers", response_model=list[ListingFeeWaiverRead])
def get_waivers(db: Session = Depends(get_db)):
    return db.scalars(select(ListingFeeWaiver).order_by(ListingFeeWaiver.id.desc()).limit(100)).all()


@admin_router.post("/waivers/{waiver_id}/revoke", response_model=ListingFeeWaiverRead)
def post_revoke_waiver(waiver_id: int, admin: AdminUser = Depends(require_super_admin), db: Session = Depends(get_db)):
    return controls_crud.revoke_waiver(db, admin, waiver_id)


@admin_router.get("/reconciliation", response_model=list[ListingFeeReconciliationFinding])
def get_reconciliation(db: Session = Depends(get_db)):
    return controls_crud.reconcile_ledger(db)
