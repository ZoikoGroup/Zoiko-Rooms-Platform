"""Listing Fee controls around the payment itself: the host's refund request,
discount codes, waiver cancellation and the daily reconciliation."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crud import listing_fee as fee_crud
from app.crud import notification as notif_crud
from app.crud.audit import log_audit_event
from app.models.admin_user import AdminUser
from app.models.listing import Listing
from app.models.listing_fee import (
    ListingFeePayment,
    ListingFeePromotion,
    ListingFeeRefundRequest,
    ListingFeeWaiver,
)
from app.models.notification import Notification
from app.schemas.listing_fee import ListingFeeRefundCreate
from app.services import stripe_client

logger = logging.getLogger(__name__)

RECONCILE_DAYS = 35


def latest_refund_request(db: Session, payment_id: int) -> ListingFeeRefundRequest | None:
    return db.scalar(
        select(ListingFeeRefundRequest).where(ListingFeeRefundRequest.payment_id == payment_id)
        .order_by(ListingFeeRefundRequest.id.desc()).limit(1)
    )


def request_host_refund(db: Session, payment: ListingFeePayment, reason: str) -> ListingFeeRefundRequest:
    if payment.status != "SUCCEEDED" or not fee_crud.is_listing_fee_payment_refund_eligible(db, payment):
        raise HTTPException(status.HTTP_409_CONFLICT, "This payment isn't eligible for a refund")
    latest = latest_refund_request(db, payment.id)
    if latest is not None and latest.status == "OPEN":
        raise HTTPException(status.HTTP_409_CONFLICT, "You've already asked for a refund of this payment")
    request = ListingFeeRefundRequest(payment_id=payment.id, reason=reason.strip())
    db.add(request)
    db.commit()
    notif_crud.notify_all_super_admins(
        db, title="Listing Fee refund requested",
        message=f"A host asked for a refund of Listing Fee payment #{payment.id}: {request.reason}",
        notification_type="listing_fee.refund_requested", related_entity_type="listing_fee_payment",
        related_entity_id=str(payment.id),
    )
    db.commit()
    db.refresh(request)
    return request


def decide_refund_request(
    db: Session, admin: AdminUser, request_id: int, *, approve: bool, note: str, correlation_id: str = "",
) -> ListingFeeRefundRequest:
    request = db.scalar(
        select(ListingFeeRefundRequest).where(ListingFeeRefundRequest.id == request_id).with_for_update()
    )
    if request is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Refund request not found")
    if request.status != "OPEN":
        raise HTTPException(status.HTTP_409_CONFLICT, "This request has already been decided")
    payment = fee_crud.get_payment_or_404(db, request.payment_id)
    if approve:
        refunded = sum(
            float(r.amount) for r in fee_crud.list_listing_fee_refunds_for_payment(db, payment.id)
            if r.status != "FAILED"
        )
        remaining = round(float(payment.amount) - refunded, 2)
        if remaining <= 0:
            raise HTTPException(status.HTTP_409_CONFLICT, "Nothing is left to refund on this payment")
        fee_crud.request_refund(
            db, admin, payment,
            ListingFeeRefundCreate(
                amount=remaining, reason=request.reason, idempotency_key=f"host-request:{request.id}",
            ),
            correlation_id=correlation_id,
        )
    request.status = "APPROVED" if approve else "DECLINED"
    request.decision_note = note.strip()
    request.decided_by_admin_id = admin.id
    request.decided_at = datetime.now(timezone.utc)
    log_audit_event(db, admin, f"listing_fee.refund_request_{request.status.lower()}", "listing_fee_payment",
                    str(payment.id), correlation_id, reason=request.decision_note)
    notif_crud.notify_user_by_party(
        db, payment.party_id,
        title="Refund approved" if approve else "Refund request declined",
        message=("Your Listing Fee refund is on its way." if approve
                 else f"Your Listing Fee refund request was declined. {request.decision_note}".strip()),
        notification_type="listing_fee.refund_decided", related_entity_type="listing_fee_payment",
        related_entity_id=str(payment.id),
    )
    db.commit()
    return request


def create_promotion(db: Session, admin: AdminUser, data: dict) -> ListingFeePromotion:
    data = {**data, "code": data["code"].strip().upper()}
    if bool(data.get("percent_off")) == bool(data.get("amount_off_minor")):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give either a percentage or an amount off")
    if db.scalar(select(ListingFeePromotion.id).where(ListingFeePromotion.code == data["code"])) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "That code already exists")
    data["starts_on"] = data.get("starts_on") or date.today()
    promotion = ListingFeePromotion(**data, created_by_admin_id=admin.id)
    db.add(promotion)
    db.commit()
    log_audit_event(db, admin, "listing_fee_promotion.create", "listing_fee_promotion", str(promotion.id))
    db.commit()
    return promotion


def deactivate_promotion(db: Session, admin: AdminUser, promotion_id: int) -> ListingFeePromotion:
    promotion = db.get(ListingFeePromotion, promotion_id)
    if promotion is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Discount code not found")
    promotion.is_active = False
    log_audit_event(db, admin, "listing_fee_promotion.deactivate", "listing_fee_promotion", str(promotion.id))
    db.commit()
    return promotion


def revoke_waiver(db: Session, admin: AdminUser, waiver_id: int) -> ListingFeeWaiver:
    """Cancels a waiver. A listing that was live only because of it comes off
    the site and waits for payment."""
    waiver = db.get(ListingFeeWaiver, waiver_id)
    if waiver is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Waiver not found")
    if waiver.revoked_at is not None:
        return waiver
    waiver.revoked_at = datetime.now(timezone.utc)
    db.flush()
    listing = db.get(Listing, waiver.listing_id)
    if listing.state in ("PUBLISHED", "PAUSED") and not fee_crud.listing_fee_is_paid(db, listing.id):
        listing.state = "APPROVED"
        listing.paused_at = None
        notif_crud.notify_user_by_party(
            db, listing.party_id, title="Your fee waiver was cancelled",
            message=f'"{listing.name}" is no longer public. Pay the Listing Fee from My Listings to relist it.',
            notification_type="listing_fee.waiver_revoked", related_entity_type="listing",
            related_entity_id=listing.id,
        )
    log_audit_event(db, admin, "listing_fee.waiver_revoked", "listing", listing.id)
    db.commit()
    return waiver


def reconcile_ledger(db: Session, *, now: datetime | None = None) -> list[dict]:
    """Compares recent Listing Fee payments with Stripe and with the listings
    they paid for. Read-only: returns what a person should look at."""
    now = now or datetime.now(timezone.utc)
    payments = db.scalars(
        select(ListingFeePayment).where(
            ListingFeePayment.status == "SUCCEEDED",
            ListingFeePayment.created_at >= now - timedelta(days=RECONCILE_DAYS),
        ).order_by(ListingFeePayment.id)
    ).all()
    findings: list[dict] = []

    def found(payment: ListingFeePayment, issue: str) -> None:
        findings.append({"payment_id": payment.id, "listing_id": payment.listing_id, "issue": issue})

    covering: dict[str, int] = {}
    for payment in payments:
        refunds = fee_crud.list_listing_fee_refunds_for_payment(db, payment.id)
        refunded = round(sum(float(r.amount) for r in refunds if r.status in ("REFUNDED", "PARTIALLY_REFUNDED")), 2)
        if refunded < float(payment.amount):
            if payment.service_started_at is None and payment.recovery_deadline_at is not None:
                deadline = fee_crud._as_utc(payment.recovery_deadline_at)
                if deadline < now:
                    found(payment, "Paid, past the deadline, never published and not refunded")
            if payment.expires_at is None or fee_crud._as_utc(payment.expires_at) > now:
                if payment.listing_id in covering:
                    found(payment, f"Second paid fee for this listing (also payment #{covering[payment.listing_id]})")
                covering[payment.listing_id] = payment.id
        elif db.get(Listing, payment.listing_id).state == "PUBLISHED" and not fee_crud.listing_fee_is_paid(
            db, payment.listing_id,
        ):
            found(payment, "Fully refunded but the listing is still published")
        if not stripe_client.is_configured() or not payment.provider_payment_intent_id:
            continue
        try:
            intent = stripe_client.retrieve_payment_intent(payment_intent_id=payment.provider_payment_intent_id)
            if intent["status"] != "succeeded" or intent["amount_received"] != stripe_client.to_minor_units(
                float(payment.amount), payment.currency,
            ) or intent["currency"].upper() != payment.currency.upper():
                found(payment, "Stripe's payment doesn't match ours (status, amount or currency)")
            at_stripe = stripe_client.retrieve_amount_refunded(payment_intent_id=payment.provider_payment_intent_id)
            if at_stripe is not None and at_stripe != stripe_client.to_minor_units(refunded, payment.currency):
                found(payment, "Refunded total differs from Stripe")
        except Exception:
            logger.exception("listing_fee: reconciliation could not read payment %s", payment.id)
            found(payment, "Could not be checked with Stripe")
    return findings


def run_daily_reconciliation(db: Session) -> int:
    """Once a day, tells super admins if anything doesn't add up."""
    day = date.today().isoformat()
    already = db.scalar(
        select(Notification.id).where(
            Notification.notification_type == "listing_fee.reconciliation", Notification.related_entity_id == day,
        ).limit(1)
    )
    if already is not None:
        return 0
    findings = reconcile_ledger(db)
    if findings:
        notif_crud.notify_all_super_admins(
            db, title="Listing Fee reconciliation found problems",
            message=f"{len(findings)} item(s) to check, e.g. payment #{findings[0]['payment_id']}: "
                    f"{findings[0]['issue']}. See Finance > Listing Fee controls.",
            notification_type="listing_fee.reconciliation", related_entity_type="listing_fee_reconciliation",
            related_entity_id=day,
        )
        db.commit()
    return len(findings)
