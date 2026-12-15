"""ZR-PAY-002 Section 8/12: the Listing Fee is the only payment Zoiko Rooms
collects for itself -- a direct fee-collector/merchant relationship, quoted
and charged straight into Zoiko's own Stripe balance (never a Connect
destination). Mirrors the rent domain's real-Stripe-or-simulated-fallback
posture (app/services/stripe_client.py) and its dispatch/webhook-confirm
shape (crud/payment_provider.py), but is kept fully independent of it: no
shared tables, no shared crud calls into models/finance.py, per Section
12.1's architecture rule."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

from fastapi import HTTPException, status
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app.core.config import settings
from app.core.listing_fee_receipt_documents import save_listing_fee_receipt_document
from app.crud.audit import log_audit_event
from app.crud.events import emit_event
from app.crud.ids import new_id
from app.services.policy import get_policy
from app.crud import notification as notif_crud
from app.models.admin_user import AdminUser
from app.models.domain_event import DomainEvent
from app.models.listing import Listing
from app.models.notification import Notification
from app.schemas.listing_fee import ListingFeeRefundCreate
from app.models.listing_fee import (
    LISTING_FEE_QUOTE_TTL_SECONDS,
    LISTING_FEE_TAX_BEHAVIORS,
    ListingFeePayment,
    ListingFeePolicy,
    ListingFeePromotion,
    ListingFeeProviderEvent,
    ListingFeeQuote,
    ListingFeeReceipt,
    ListingFeeRefund,
    ListingFeeWaiver,
)
from app.models.party import Party
from app.services import stripe_client

logger = logging.getLogger("uvicorn.error")

DEFAULT_JURISDICTION = "England"


def _round2(amount) -> float:
    return round(float(amount), 2)


def listing_jurisdiction_code(listing: Listing) -> str | None:
    """Same room -> property traversal crud/payment_provider.py:
    obligation_jurisdiction_code already uses for the rent domain, applied
    to a Listing instead of an Obligation."""
    if listing.room and listing.room.property:
        return listing.room.property.jurisdiction_code
    return None


# ZR-PAY-CFG-001 Section 2.2: the exact copy the listing flow shows when a
# market has no chargeable price.
LISTING_FEE_UNAVAILABLE_MESSAGE = "Listing fee currently unavailable in this market."


def is_listing_fee_reason(reason: str) -> bool:
    """True for the publish-eligibility lines that are about the fee itself
    ("Listing Fee has not been paid" / LISTING_FEE_UNAVAILABLE_MESSAGE)."""
    return "listing fee" in reason.lower()


def listing_fee_checkout_blockers(db: Session, listing: Listing) -> list[str]:
    """ZR-LF-001: the fee is the last step before publishing -- checkout is
    only offered once identity, property, authority and compliance are all
    done. Returns every publish-eligibility reason except the fee's own."""
    from app.crud.listing import check_publish_eligibility

    return [r for r in check_publish_eligibility(db, listing) if not is_listing_fee_reason(r)]


# ZR-LF-001 funnel: fee_viewed -> checkout_started -> checkout_completed,
# with checkout_cancelled / checkout_failed as the drop-off exits.
LISTING_FEE_FUNNEL_EVENTS = ("fee_viewed", "checkout_started", "checkout_completed", "checkout_cancelled", "checkout_failed")


def record_funnel_event(
    db: Session, name: str, listing_id: str, *, party_id: int | None = None, payment_id: int | None = None,
    payload: dict | None = None, correlation_id: str = "",
) -> None:
    """One `listing_fee.funnel.<name>` domain event. Written in the caller's
    transaction; the caller commits."""
    assert name in LISTING_FEE_FUNNEL_EVENTS, name
    emit_event(
        db, f"listing_fee.funnel.{name}", "listing", listing_id,
        {"listingId": listing_id, "paymentId": payment_id, **(payload or {})},
        correlation_id=correlation_id,
        actor_kind="party" if party_id else "", actor_id=str(party_id) if party_id else "",
    )


def _current_environment() -> str:
    return settings.environment.strip().lower()


def resolve_listing_fee_policy(db: Session, jurisdiction_code: str = DEFAULT_JURISDICTION, *, as_of: date | None = None) -> ListingFeePolicy:
    """The single entry point Listing Fee quoting must use -- never
    hard-code an amount or branch on jurisdiction_code directly.

    ZR-PAY-CFG-001: only an ACTIVE (approved) Price Book entry for this
    market, created in this environment (PAY-CFG-12), and effective now can
    resolve. With listing_fee_fail_closed on, it must also carry the billing
    entity and tax configuration a production charge needs (Decisions 2 and
    5). Anything missing fails closed with LISTING_FEE_UNAVAILABLE_MESSAGE --
    never an invented default price or a currency conversion (PAY-CFG-01/02)."""
    as_of = as_of or date.today()
    policy = db.scalar(
        select(ListingFeePolicy)
        .where(
            ListingFeePolicy.jurisdiction_code == jurisdiction_code,
            ListingFeePolicy.status == "ACTIVE",
            ListingFeePolicy.environment == _current_environment(),
            ListingFeePolicy.effective_from <= as_of,
            (ListingFeePolicy.effective_to.is_(None)) | (ListingFeePolicy.effective_to >= as_of),
        )
        .order_by(ListingFeePolicy.version.desc())
        .limit(1)
    )
    if not policy:
        raise HTTPException(status.HTTP_409_CONFLICT, LISTING_FEE_UNAVAILABLE_MESSAGE)
    if settings.listing_fee_fail_closed and price_activation_problems(db, policy, as_of=as_of):
        raise HTTPException(status.HTTP_409_CONFLICT, LISTING_FEE_UNAVAILABLE_MESSAGE)
    return policy


def listing_fee_available(db: Session, jurisdiction_code: str) -> bool:
    try:
        resolve_listing_fee_policy(db, jurisdiction_code)
    except HTTPException:
        return False
    return True


def price_activation_problems(db: Session, policy: ListingFeePolicy, *, as_of: date | None = None) -> list[str]:
    """Everything a Price Book entry needs before it may be charged in
    production (ZR-PAY-CFG-001 Sections 2, 3, 7 and 9.1)."""
    from app.models.market_release import MarketRelease

    as_of = as_of or date.today()
    problems: list[str] = []
    if not db.scalar(select(MarketRelease.id).where(MarketRelease.jurisdiction == policy.jurisdiction_code)):
        problems.append(f"'{policy.jurisdiction_code}' is not a configured market")
    if price_amount_minor(policy) < 0:
        problems.append("The amount cannot be negative")
    if policy.tax_behavior not in LISTING_FEE_TAX_BEHAVIORS:
        problems.append(f"Tax behavior must be one of {list(LISTING_FEE_TAX_BEHAVIORS)}")
    if not (policy.tax_rule_reference or "").strip():
        problems.append("A Finance/Tax-approved tax rule reference is required")
    entity = policy.billing_entity
    if entity is None:
        problems.append("A billing entity is required")
    else:
        if not entity.is_effective(as_of):
            problems.append(f"Billing entity {entity.code} is not active")
        if not entity.supports(policy.jurisdiction_code, policy.currency):
            problems.append(
                f"Billing entity {entity.code} is not approved to bill {policy.currency} in {policy.jurisdiction_code}"
            )
    return problems


def list_listing_fee_policies(db: Session, jurisdiction_code: str | None = None) -> list[ListingFeePolicy]:
    query = select(ListingFeePolicy).order_by(ListingFeePolicy.jurisdiction_code, ListingFeePolicy.version.desc())
    if jurisdiction_code:
        query = query.where(ListingFeePolicy.jurisdiction_code == jurisdiction_code)
    return list(db.scalars(query))


def get_listing_fee_policy_or_404(db: Session, policy_id: int) -> ListingFeePolicy:
    policy = db.get(ListingFeePolicy, policy_id)
    if not policy:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing Fee policy not found")
    return policy


def _to_amount_fields(amount_minor, amount, currency: str) -> dict:
    if amount_minor is None:
        amount_minor = stripe_client.to_minor_units(float(amount), currency)
    return {"amount_minor": int(amount_minor), "amount": stripe_client.from_minor_units(int(amount_minor), currency)}


def create_listing_fee_policy(db: Session, admin: AdminUser, data: dict, *, correlation_id: str = "") -> ListingFeePolicy:
    """Creates the next Price Book version for this market as a DRAFT --
    never chargeable until approve_listing_fee_policy (ZR-PAY-CFG-001 2.1).
    Append-only by version: a price already quoted is never edited."""
    from app.models.market_release import MarketRelease

    data = dict(data)
    jurisdiction_code = data["jurisdiction_code"].strip()
    if not db.scalar(select(MarketRelease.id).where(MarketRelease.jurisdiction == jurisdiction_code)):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"'{jurisdiction_code}' is not a configured market -- create its market release first",
        )
    data["jurisdiction_code"] = jurisdiction_code
    data["currency"] = data["currency"].strip().upper()
    data.update(_to_amount_fields(data.pop("amount_minor", None), data.get("amount"), data["currency"]))
    data.pop("quote_validity_minutes", None)
    if data.get("billing_entity_id") is not None:
        from app.crud.billing_entity import get_billing_entity_or_404

        get_billing_entity_or_404(db, data["billing_entity_id"])

    latest = db.scalar(
        select(ListingFeePolicy)
        .where(ListingFeePolicy.jurisdiction_code == jurisdiction_code)
        .order_by(ListingFeePolicy.version.desc())
        .limit(1)
    )
    next_version = (latest.version + 1) if latest else 1

    data.update(
        version=next_version, status="DRAFT", environment=_current_environment(), created_by_admin_id=admin.id,
    )
    policy = ListingFeePolicy(**data)
    db.add(policy)
    db.commit()
    db.refresh(policy)

    log_audit_event(
        db, admin, "listing_fee_policy.create", "listing_fee_policy", str(policy.id), correlation_id,
        reason=f"jurisdiction={jurisdiction_code}; version={next_version}; status=DRAFT",
    )
    db.commit()
    return policy


def update_listing_fee_policy(
    db: Session, admin: AdminUser, policy: ListingFeePolicy, updates: dict, *, correlation_id: str = "",
) -> ListingFeePolicy:
    """Only a DRAFT may be edited -- once approved, a price is part of the
    commercial record and changes need a new version."""
    if policy.status != "DRAFT":
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"A {policy.status.lower()} price can't be edited -- create a new version instead",
        )
    updates = {k: v for k, v in updates.items() if v is not None}
    updates.pop("quote_validity_minutes", None)
    if "currency" in updates:
        updates["currency"] = updates["currency"].strip().upper()
    currency = updates.get("currency", policy.currency)
    if "amount_minor" in updates or "amount" in updates:
        updates.update(_to_amount_fields(updates.pop("amount_minor", None), updates.get("amount"), currency))
    if updates.get("billing_entity_id") is not None:
        from app.crud.billing_entity import get_billing_entity_or_404

        get_billing_entity_or_404(db, updates["billing_entity_id"])
    for field, value in updates.items():
        setattr(policy, field, value)
    db.commit()
    db.refresh(policy)

    log_audit_event(
        db, admin, "listing_fee_policy.update", "listing_fee_policy", str(policy.id), correlation_id,
        reason=f"jurisdiction={policy.jurisdiction_code}; version={policy.version}",
    )
    db.commit()
    return policy


def approve_listing_fee_policy(
    db: Session, admin: AdminUser, policy: ListingFeePolicy, *, correlation_id: str = "",
) -> ListingFeePolicy:
    """DRAFT -> ACTIVE. Refuses unless everything a production charge needs
    is in place (market, tax rule, billing entity approved for this market
    and currency). The previously ACTIVE price for the same market and
    environment is RETIRED in the same transaction, so exactly one ACTIVE
    price can ever resolve."""
    if policy.status != "DRAFT":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a draft price can be approved")
    problems = price_activation_problems(db, policy)
    if problems:
        raise HTTPException(status.HTTP_409_CONFLICT, {"message": "This price can't be activated yet", "reasons": problems})

    previous = db.scalars(
        select(ListingFeePolicy).where(
            ListingFeePolicy.jurisdiction_code == policy.jurisdiction_code,
            ListingFeePolicy.environment == policy.environment,
            ListingFeePolicy.status == "ACTIVE",
            ListingFeePolicy.id != policy.id,
        )
    ).all()
    for old in previous:
        old.status = "RETIRED"
    policy.status = "ACTIVE"
    policy.approved_by_admin_id = admin.id
    policy.approved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(policy)

    retired_ids = ",".join(str(o.id) for o in previous) or "none"
    log_audit_event(
        db, admin, "listing_fee_policy.approve", "listing_fee_policy", str(policy.id), correlation_id,
        reason=f"jurisdiction={policy.jurisdiction_code}; version={policy.version}; retired={retired_ids}",
    )
    db.commit()
    return policy


def retire_listing_fee_policy(
    db: Session, admin: AdminUser, policy: ListingFeePolicy, *, correlation_id: str = "",
) -> ListingFeePolicy:
    if policy.status == "RETIRED":
        raise HTTPException(status.HTTP_409_CONFLICT, "This price is already retired")
    policy.status = "RETIRED"
    db.commit()
    db.refresh(policy)
    log_audit_event(
        db, admin, "listing_fee_policy.retire", "listing_fee_policy", str(policy.id), correlation_id,
        reason=f"jurisdiction={policy.jurisdiction_code}; version={policy.version}",
    )
    db.commit()
    return policy


def price_amount_minor(policy: ListingFeePolicy) -> int:
    if policy.amount_minor is not None:
        return int(policy.amount_minor)
    return stripe_client.to_minor_units(float(policy.amount), policy.currency)


def compute_tax_minor(amount_minor: int, tax_rate: float, tax_behavior: str) -> tuple[int, int, int]:
    """Returns (fee_minor, tax_minor, total_minor). EXCLUSIVE adds tax on
    top; INCLUSIVE identifies the tax already contained in the price
    without adding it again (ZR-PAY-CFG-001 Section 3.2)."""
    rate = Decimal(str(tax_rate))
    amount = Decimal(amount_minor)
    if tax_behavior == "INCLUSIVE":
        tax = (amount - amount / (Decimal(1) + rate)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return int(amount - tax), int(tax), int(amount)
    tax = (amount * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return int(amount), int(tax), int(amount + tax)


def to_policy_snapshot(policy: ListingFeePolicy) -> dict:
    """The dict frozen onto ListingFeeQuote.policy_snapshot -- an immutable
    record of which price priced this quote (ZR-PAY-CFG-001 8.1: market,
    currency, amount + Price Book version, tax mode/amount/rule, billing
    entity), never a live reference."""
    from app.crud.billing_entity import billing_entity_snapshot

    entity = policy.billing_entity
    return {
        "jurisdiction": policy.jurisdiction_code,
        "market": policy.jurisdiction_code,
        "policy_id": policy.id,
        "policy_version": policy.version,
        "price_book_version": policy.version,
        "environment": policy.environment,
        "currency": policy.currency,
        "amount_minor": price_amount_minor(policy),
        "legal_entity_name": entity.customer_facing_name() if entity else policy.legal_entity_name,
        "tax_registration_number": entity.tax_registration_number if entity else policy.tax_registration_number,
        "billing_entity": billing_entity_snapshot(entity) if entity else None,
        "tax_rate": float(policy.tax_rate),
        "tax_behavior": policy.tax_behavior,
        "tax_rule_reference": policy.tax_rule_reference,
        "refund_eligible": policy.refund_eligible,
        "refund_window_days": policy.refund_window_days,
        "disclosure_text": policy.disclosure_text,
        "duration_days": policy.duration_days,
        "auto_refund_after_hours": settings.listing_fee_auto_refund_after_hours or None,
    }


def get_quote_or_404(db: Session, quote_id: int) -> ListingFeeQuote:
    quote = db.get(ListingFeeQuote, quote_id)
    if not quote:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing Fee quote not found")
    return quote


def find_promotion(db: Session, code: str, jurisdiction_code: str, listing_id: str, *, lock: bool = False):
    """The usable discount code, or a 409 saying it isn't. A use is a paid or
    in-progress checkout; an abandoned one that FAILED doesn't count."""
    invalid = HTTPException(status.HTTP_409_CONFLICT, "This discount code isn't valid for this listing")
    query = select(ListingFeePromotion).where(ListingFeePromotion.code == code.strip().upper())
    promotion = db.scalar(query.with_for_update() if lock else query)
    today = date.today()
    if (
        promotion is None or not promotion.is_active or promotion.jurisdiction_code != jurisdiction_code
        or promotion.starts_on > today or (promotion.ends_on is not None and promotion.ends_on < today)
    ):
        raise invalid
    used = db.execute(
        select(ListingFeePayment.listing_id)
        .join(ListingFeeQuote, ListingFeeQuote.id == ListingFeePayment.quote_id)
        .where(ListingFeeQuote.promotion_id == promotion.id, ListingFeePayment.status.in_(("SUCCEEDED", "PENDING")))
    ).scalars().all()
    if listing_id in used or (promotion.max_redemptions is not None and len(used) >= promotion.max_redemptions):
        raise invalid
    return promotion


def create_quote(
    db: Session, listing: Listing, party: Party, *, correlation_id: str = "", billing_country: str = "",
    promo_code: str = "",
) -> ListingFeeQuote:
    """ZR-PAY-002 Section 8.1/12.2 POST /listing-fees/quotes. Resolves amount/
    tax/currency from the listing's own jurisdiction (falling back to
    DEFAULT_JURISDICTION, same fallback crud/payment_provider.py:
    renter_pay_obligation uses) and freezes them -- a later checkout never
    re-resolves the policy, structurally preventing the 'currency or country
    changes between fee quote and checkout creation' scenario."""
    jurisdiction_code = listing_jurisdiction_code(listing) or DEFAULT_JURISDICTION
    policy = resolve_listing_fee_policy(db, jurisdiction_code)

    price_minor = price_amount_minor(policy)
    promotion = find_promotion(db, promo_code, jurisdiction_code, listing.id) if promo_code.strip() else None
    discount_minor = 0
    if promotion is not None:
        discount_minor = (
            int((Decimal(price_minor) * promotion.percent_off / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            if promotion.percent_off else (promotion.amount_off_minor or 0)
        )
        if discount_minor >= price_minor:
            raise HTTPException(status.HTTP_409_CONFLICT, "This discount code isn't valid for this listing")
    country = billing_country.strip().upper()
    country_rates = policy.country_tax_rates or {}
    tax_rate = float(country_rates.get(country, policy.tax_rate))

    fee_minor, tax_minor, total_minor = compute_tax_minor(price_minor - discount_minor, tax_rate, policy.tax_behavior)
    amount = stripe_client.from_minor_units(fee_minor, policy.currency)
    quote = ListingFeeQuote(
        listing_id=listing.id,
        party_id=party.id,
        amount=amount,
        tax_amount=stripe_client.from_minor_units(tax_minor, policy.currency),
        total_amount=stripe_client.from_minor_units(total_minor, policy.currency),
        amount_minor=fee_minor,
        tax_amount_minor=tax_minor,
        total_amount_minor=total_minor,
        currency=policy.currency,
        policy_snapshot={
            **to_policy_snapshot(policy), "tax_rate": tax_rate,
            "billing_country": country, "country_tax": bool(country_rates),
            "discount_minor": discount_minor, "promo_code": promotion.code if promotion else None,
        },
        promotion_id=promotion.id if promotion else None,
        # ZR-PAY-CFG-001 Decision 6: 30 minutes, fixed.
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=LISTING_FEE_QUOTE_TTL_SECONDS),
    )
    db.add(quote)
    db.commit()
    db.refresh(quote)

    emit_event(
        db, "listing_fee.quoted", "listing_fee_quote", str(quote.id),
        {"listingId": listing.id, "amount": amount, "currency": policy.currency},
        correlation_id=correlation_id, actor_kind="party", actor_id=str(party.id),
    )
    record_funnel_event(
        db, "fee_viewed", listing.id, party_id=party.id,
        payload={"quoteId": quote.id, "market": jurisdiction_code, "currency": policy.currency},
        correlation_id=correlation_id,
    )
    db.commit()
    return quote


def get_payment_or_404(db: Session, payment_id: int) -> ListingFeePayment:
    payment = db.get(ListingFeePayment, payment_id)
    if not payment:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing Fee payment not found")
    return payment


def get_payment_by_checkout_session_id(db: Session, checkout_session_id: str) -> ListingFeePayment:
    """The return leg of create_checkout's Stripe-hosted redirect: resolves
    Stripe's own `{CHECKOUT_SESSION_ID}` (substituted into success_url/
    cancel_url) back to the ListingFeePayment it belongs to -- a plain
    lookup against our own provider_checkout_session_id column (set at
    checkout creation time, before Stripe's own PaymentIntent even exists;
    see create_checkout_session's own docstring for why that column, not
    provider_payment_intent_id, is what's known immediately). Fails closed
    (404) on anything that doesn't resolve to one of our own payments, same
    posture as every other *_or_404 lookup in this module.

    Self-heals a still-PENDING result by asking Stripe directly, right now,
    whether it already knows this session succeeded (retrieve_checkout_session)
    -- the customer's own return trip here must not be left hostage to
    webhook delivery having already happened by the time they land on this
    page (local dev without `stripe listen` running, or ordinary webhook
    latency in any environment). The webhook remains the authoritative
    completion path for every other caller (this reconciliation only ever
    runs when a customer is actually looking at this specific payment's
    result) -- _complete_payment_success's own already-SUCCEEDED guard
    makes a redundant webhook delivery afterward a no-op either way."""
    payment = db.scalar(
        select(ListingFeePayment).where(ListingFeePayment.provider_checkout_session_id == checkout_session_id)
    )
    if not payment:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Checkout session not found")

    if payment.status == "PENDING":
        _reconcile_pending_checkout(db, payment)
        db.refresh(payment)

    return payment


CHECKOUT_EXPIRED_MESSAGE = "The checkout session expired before payment was completed."


def _reconcile_pending_checkout(db: Session, payment: ListingFeePayment, *, correlation_id: str = "") -> str:
    """Asks Stripe where a PENDING payment's hosted checkout actually stands
    and settles our row to match. Returns the session's hosted URL while it
    is still open (so a repeat checkout attempt resumes it instead of
    opening a second, separately payable session), "" otherwise.

    paid                      -> SUCCEEDED
    expired                   -> FAILED (quietly -- the lister walked away)
    complete but still unpaid -> stays PENDING: an async method is settling,
                                 and starting a new checkout now could
                                 charge twice, so callers must refuse one."""
    session = stripe_client.retrieve_checkout_session(checkout_session_id=payment.provider_checkout_session_id)
    if not session:
        return ""
    if session.get("payment_status") == "paid":
        if session.get("payment_intent_id") and not payment.provider_payment_intent_id:
            payment.provider_payment_intent_id = session["payment_intent_id"]
            db.commit()
        _complete_payment_success(db, payment, correlation_id=correlation_id)
        return ""
    if session.get("status") == "expired":
        _complete_payment_failure(db, payment, CHECKOUT_EXPIRED_MESSAGE, correlation_id=correlation_id, notify=False)
        return ""
    if session.get("status") == "open":
        return session.get("url") or ""
    return ""


def list_listing_fee_payments_for_party(db: Session, party_id: int) -> list[ListingFeePayment]:
    """ZR-PAY-002 Section 3.2: the lister's own 'Listing fee receipts' view."""
    return list(
        db.scalars(
            select(ListingFeePayment)
            .where(ListingFeePayment.party_id == party_id)
            .order_by(ListingFeePayment.created_at.desc())
        )
    )


def list_listing_fee_refunds_for_payment(db: Session, payment_id: int) -> list[ListingFeeRefund]:
    """ZR-PAY-002 Section 8.4: 'Required customer behavior' for every refund
    state (REFUND_REQUESTED/PROCESSING/REFUNDED/FAILED) implies the lister
    can see it -- issuing a refund stays admin-restricted (Section 11), but
    viewing one's own payment's refund history does not."""
    return list(
        db.scalars(
            select(ListingFeeRefund)
            .where(ListingFeeRefund.payment_id == payment_id)
            .order_by(ListingFeeRefund.created_at.desc())
        )
    )


def assert_room_change_allowed(db: Session, listing: Listing, new_room_id: int | None) -> None:
    """ZR-LF-001: the fee is for one listing of one room. Once it is paid,
    pointing the listing at a different room would let a single fee cover
    another property -- refused (a new listing, with its own fee, is the way
    to list the other room)."""
    if new_room_id is None or new_room_id == listing.room_id or listing.room_id is None:
        return
    if listing_fee_is_paid(db, listing.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This listing's fee is already paid for its current room. Create a new listing to list a different room.",
        )


def flag_possible_duplicate_listing(db: Session, listing: Listing, party: Party, *, correlation_id: str = "") -> bool:
    """Informational: another listing by the same host for the same room
    already has a paid fee. Audited and shown to super admins so a listing
    recreated to reset or dodge the fee can be reviewed. Never blocks."""
    if listing.room_id is None:
        return False
    other_ids = db.scalars(
        select(Listing.id).where(Listing.room_id == listing.room_id, Listing.id != listing.id, Listing.party_id == party.id)
    ).all()
    paid_other = next((other for other in other_ids if listing_fee_is_paid(db, other)), None)
    if paid_other is None:
        return False
    already = db.scalar(
        select(DomainEvent.id).where(
            DomainEvent.event_type == "listing_fee.duplicate_listing_suspected", DomainEvent.resource_id == listing.id,
        ).limit(1)
    )
    if already is not None:
        return True
    log_audit_event(
        db, None, "listing_fee.duplicate_listing_suspected", "listing", listing.id, correlation_id,
        reason=f"room {listing.room_id} already has paid listing {paid_other}",
    )
    emit_event(
        db, "listing_fee.duplicate_listing_suspected", "listing", listing.id,
        {"listingId": listing.id, "roomId": listing.room_id, "paidListingId": paid_other},
        correlation_id=correlation_id, actor_kind="party", actor_id=str(party.id),
    )
    notif_crud.notify_all_super_admins(
        db,
        title="Possible duplicate listing",
        message=(
            f"Listing {listing.id} is for the same room as listing {paid_other}, whose Listing Fee is already paid. "
            "Check it is not a copy made to avoid or reset the fee."
        ),
        notification_type="listing_fee.duplicate_listing_suspected",
        related_entity_type="listing", related_entity_id=listing.id,
    )
    db.commit()
    return True


def listing_fee_is_paid(db: Session, listing_id: str) -> bool:
    """The one query used both by api/crud/listing.py:check_publish_eligibility
    (an informational signal on the admin review screen) and by
    crud/listing._require_listing_fee_paid_if_applicable (the actual hard
    publication gate -- ZR-PAY-002 A7/8.3). Paying the fee must never be
    treated as satisfying the other publication gates (identity/property/
    authority/compliance) -- this function only ever answers one question.

    A payment whose refunds reached REFUNDED (the whole fee returned) no
    longer counts: the lister has their money back, so the listing must pay
    again before it can be published again. Partial refunds still count.
    Neither does a payment under an OPEN or LOST chargeback -- the bank has
    pulled the funds back; a WON dispute counts again. Nor does one whose listing period
    has ended. A recorded waiver still in its period counts like a payment."""
    now = datetime.now(timezone.utc)
    waived = db.scalar(
        select(ListingFeeWaiver.id)
        .where(
            ListingFeeWaiver.listing_id == listing_id, ListingFeeWaiver.revoked_at.is_(None),
            or_(ListingFeeWaiver.expires_at.is_(None), ListingFeeWaiver.expires_at > now),
        )
        .limit(1)
    )
    if waived is not None:
        return True
    fully_refunded = (
        select(ListingFeeRefund.id)
        .where(ListingFeeRefund.payment_id == ListingFeePayment.id, ListingFeeRefund.status == "REFUNDED")
        .exists()
    )
    return (
        db.scalar(
            select(ListingFeePayment.id)
            .where(
                ListingFeePayment.listing_id == listing_id,
                ListingFeePayment.status == "SUCCEEDED",
                ~fully_refunded,
                or_(ListingFeePayment.dispute_status.is_(None), ListingFeePayment.dispute_status == "WON"),
                or_(ListingFeePayment.expires_at.is_(None), ListingFeePayment.expires_at > now),
            )
            .limit(1)
        )
        is not None
    )


def is_listing_fee_payment_refund_eligible(db: Session, payment: ListingFeePayment) -> bool:
    """ZR-PAY-002 Section 8.4: 'REFUND_ELIGIBLE -- Display only when
    commercial policy/jurisdiction configuration permits.' Resolved from the
    frozen policy_snapshot on the payment's own quote -- the policy that
    actually priced it, never whatever policy happens to be current now
    (same discipline as every other snapshot-reproducible calculation in
    this codebase). Informational only: it does not itself gate whether a
    restricted admin may call request_refund -- 'role/policy' in Section
    11's permission table is the admin's own restricted judgment, informed
    by this signal, not mechanically blocked by it."""
    if payment.status != "SUCCEEDED" or payment.dispute_status in ("OPEN", "LOST"):
        return False
    already_refunded = sum(
        _round2(r.amount) for r in payment.refunds
        if r.status in ("REQUESTED", "PROCESSING", "PARTIALLY_REFUNDED", "REFUNDED")
    )
    if already_refunded >= _round2(float(payment.amount)):
        return False

    snapshot = payment.quote.policy_snapshot or {}
    if not snapshot.get("refund_eligible", False):
        return False
    window_days = snapshot.get("refund_window_days")
    if window_days is None:
        return True
    if payment.paid_at is None:
        return False
    return datetime.now(timezone.utc) <= payment.paid_at + timedelta(days=window_days)


def create_checkout(
    db: Session, quote: ListingFeeQuote, party: Party, *, idempotency_key: str, billing_country: str,
    frontend_origin: str = "", correlation_id: str = "",
) -> tuple[ListingFeePayment, str]:
    """ZR-PAY-002 Section 8.2/12.2 POST /listing-fees/checkout-sessions.
    Returns (payment, checkout_url) -- checkout_url is Stripe's own hosted
    payment page; the frontend does a real browser redirect there (never
    renders its own card form -- Section 8.2's PCI boundary, met here by
    Stripe's hosted page rather than an embedded component). Amount/currency
    come from the quote, never re-resolved. Get-or-create by idempotency
    key, same retried-request guard as crud/finance.py:request_refund.

    frontend_origin is the caller's own resolved, CORS-allowlist-validated
    request Origin (see api/routes/listing_fees.py:_resolve_frontend_origin)
    -- not settings.frontend_url directly. A static config value can drift
    out of sync with whatever port/host the browser is actually being
    served from (a local Next.js dev server auto-increments its port when
    the default is taken); redirecting back to wherever the browser
    genuinely came from is self-correcting and avoids that drift. Falls
    back to settings.frontend_url when the caller didn't resolve one (e.g.
    a test calling this directly).

    success_url/cancel_url embed the literal `{CHECKOUT_SESSION_ID}`
    placeholder Stripe substitutes on redirect -- never this payment's own
    id -- so the DB insert below can stay exactly where it was (after the
    Stripe call returns, not before): the frontend resolves that session id
    back to this payment via get_payment_by_checkout_session_id once the
    customer returns, rather than this function needing to know its own
    not-yet-created row's id up front."""
    existing = db.scalar(select(ListingFeePayment).where(ListingFeePayment.idempotency_key == idempotency_key))
    if existing:
        if existing.quote_id != quote.id:
            raise HTTPException(status.HTTP_409_CONFLICT, "This idempotency key was already used for a different checkout")
        # A retried request gets the same live hosted page back, not an
        # empty URL the frontend can't redirect to.
        checkout_url = ""
        if existing.status == "PENDING":
            checkout_url = _reconcile_pending_checkout(db, existing, correlation_id=correlation_id)
            db.refresh(existing)
        return existing, checkout_url

    if quote.party_id != party.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This quote does not belong to you")
    if datetime.now(timezone.utc) >= quote.expires_at:
        raise HTTPException(status.HTTP_409_CONFLICT, "This quote has expired -- request a new one")
    snapshot = quote.policy_snapshot or {}
    if snapshot.get("country_tax") and snapshot.get("billing_country") != billing_country.strip().upper():
        raise HTTPException(status.HTTP_409_CONFLICT, "The tax depends on your billing country -- request a new quote")

    # Serialize checkout starts per listing (a no-op on SQLite), so two tabs
    # can't both pass the checks below and each open a payable session.
    db.scalar(select(Listing.id).where(Listing.id == quote.listing_id).with_for_update())
    if listing_fee_is_paid(db, quote.listing_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "The Listing Fee for this listing has already been paid")

    # Each click mints a fresh idempotency key, so the key alone can't stop
    # a second session: a lister who opens checkout twice (another tab, the
    # back button) must land on the session they already have, never on a
    # second one that could be paid as well.
    pending_payments = db.scalars(
        select(ListingFeePayment)
        .where(ListingFeePayment.listing_id == quote.listing_id, ListingFeePayment.status == "PENDING")
        .order_by(ListingFeePayment.created_at.desc())
    ).all()
    for pending in pending_payments:
        try:
            checkout_url = _reconcile_pending_checkout(db, pending, correlation_id=correlation_id)
        except Exception:
            logger.exception("listing_fee: could not reconcile pending checkout (payment_id=%s)", pending.id)
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The payment provider could not be reached -- please try again")
        db.refresh(pending)
        if pending.status == "SUCCEEDED":
            raise HTTPException(status.HTTP_409_CONFLICT, "The Listing Fee for this listing has already been paid")
        if checkout_url:
            return pending, checkout_url
        if pending.status == "PENDING" and stripe_client.is_configured():
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A Listing Fee payment for this listing is still being processed -- please wait for it to finish",
            )

    if quote.promotion_id:
        find_promotion(db, quote.promo_code, quote.market, quote.listing_id, lock=True)

    origin = frontend_origin or settings.frontend_url
    success_url = f"{origin}/account/host/listings?stripeCheckout=success&checkoutSessionId={{CHECKOUT_SESSION_ID}}"
    cancel_url = f"{origin}/account/host/listings?stripeCheckout=cancel&checkoutSessionId={{CHECKOUT_SESSION_ID}}"

    try:
        checkout_session_id, checkout_url = stripe_client.create_checkout_session(
            amount=float(quote.total_amount), currency=quote.currency,
            metadata={
                "domain": "listing_fee", "quote_id": str(quote.id), "listing_id": quote.listing_id,
                "market": str((quote.policy_snapshot or {}).get("market") or ""), "currency": quote.currency,
            },
            success_url=success_url, cancel_url=cancel_url,
            idempotency_key=f"listing_fee_checkout:{idempotency_key}",
        )
    except Exception:
        # ZR-PAY-002 Section 8.4: 'Show a neutral failure message; do not
        # expose gateway diagnostics.' A provider-side failure creating the
        # Checkout Session itself (rare, but possible -- network/auth
        # errors) must never surface as a raw 500 with a leaked stack trace
        # to the caller -- but it must still be logged somewhere, or a real
        # misconfiguration (bad key, wrong API version, Stripe account
        # restriction) becomes undiagnosable in production.
        logger.exception("listing_fee: create_checkout_session failed (quote_id=%s)", quote.id)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The payment provider could not be reached -- please try again")

    try:
        with db.begin_nested():
            payment = ListingFeePayment(
                quote_id=quote.id, listing_id=quote.listing_id, party_id=party.id,
                amount=quote.total_amount, currency=quote.currency, idempotency_key=idempotency_key,
                billing_country=billing_country.upper(), provider_checkout_session_id=checkout_session_id,
                # provider_payment_intent_id intentionally left unset here --
                # Stripe doesn't create one until the customer actually pays
                # (see create_checkout_session's docstring); the webhook's
                # checkout.session.completed handling backfills it.
            )
            db.add(payment)
            db.flush()
    except IntegrityError:
        # A concurrent request for this same idempotency_key won the race
        # while this one was talking to Stripe -- same SAVEPOINT idiom as
        # ingest_stripe_webhook_event's own ListingFeeProviderEvent insert.
        # Stripe's own idempotency_key above already prevented a second
        # real Checkout Session from being created there; this is just the
        # DB-level backstop, so we return the winner's row rather than
        # raising a raw 500.
        winner = db.scalar(select(ListingFeePayment).where(ListingFeePayment.idempotency_key == idempotency_key))
        if winner:
            return winner, ""
        raise
    db.commit()
    db.refresh(payment)

    emit_event(
        db, "listing_fee.checkout_started", "listing_fee_payment", str(payment.id),
        {"listingId": quote.listing_id, "amount": float(quote.total_amount), "currency": quote.currency},
        correlation_id=correlation_id, actor_kind="party", actor_id=str(party.id),
    )
    record_funnel_event(
        db, "checkout_started", quote.listing_id, party_id=party.id, payment_id=payment.id,
        payload={"amount": float(quote.total_amount), "currency": quote.currency}, correlation_id=correlation_id,
    )
    db.commit()

    # Same "no real webhook will ever arrive without real Stripe keys
    # configured" honesty as crud/payment_provider.py:renter_pay_obligation --
    # complete the payment synchronously instead of leaving it PENDING forever.
    if not stripe_client.is_configured():
        _complete_payment_success(db, payment, correlation_id=correlation_id)
        db.refresh(payment)

    return payment, checkout_url


def listing_fee_funnel(db: Session, *, days: int = 30, now: datetime | None = None) -> dict:
    """ZR-LF-001 funnel for the admin report: how many listings reached each
    stage in the window (distinct listings, so a host re-opening the fee
    screen five times counts once), plus the view -> paid conversion."""
    from sqlalchemy import func

    since = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    rows = db.execute(
        select(DomainEvent.event_type, func.count(func.distinct(DomainEvent.resource_id)))
        .where(DomainEvent.event_type.like("listing_fee.funnel.%"), DomainEvent.occurred_at >= since)
        .group_by(DomainEvent.event_type)
    ).all()
    counts = {name: 0 for name in LISTING_FEE_FUNNEL_EVENTS}
    for event_type, count in rows:
        counts[event_type.removeprefix("listing_fee.funnel.")] = count
    viewed = counts["fee_viewed"]
    return {
        "days": days,
        "since": since,
        "stages": [{"name": name, "listings": counts[name]} for name in LISTING_FEE_FUNNEL_EVENTS],
        "conversion_rate": round(counts["checkout_completed"] / viewed, 4) if viewed else None,
    }


def list_duplicate_listing_flags(db: Session, *, limit: int = 100) -> list[dict]:
    """Listings flagged by flag_possible_duplicate_listing, newest first,
    with each listing's current state so an admin can see what's live."""
    events = db.scalars(
        select(DomainEvent)
        .where(DomainEvent.event_type == "listing_fee.duplicate_listing_suspected")
        .order_by(DomainEvent.occurred_at.desc(), DomainEvent.id.desc())
        .limit(max(1, min(limit, 500)))
    ).all()
    flags = []
    for event in events:
        payload = event.payload or {}
        listing = db.get(Listing, event.resource_id)
        paid = db.get(Listing, payload.get("paidListingId")) if payload.get("paidListingId") else None
        flags.append({
            "listing_id": event.resource_id,
            "listing_name": listing.name if listing else "",
            "listing_state": listing.state if listing else "DELETED",
            "room_id": payload.get("roomId"),
            "paid_listing_id": payload.get("paidListingId") or "",
            "paid_listing_name": paid.name if paid else "",
            "paid_listing_state": paid.state if paid else "DELETED",
            "party_id": int(event.actor_id) if event.actor_id.isdigit() else None,
            "flagged_at": event.occurred_at,
        })
    return flags


def record_checkout_cancelled(db: Session, payment: ListingFeePayment, *, correlation_id: str = "") -> None:
    """The lister came back from Stripe's cancel_url. Nothing was charged:
    the payment stays PENDING (Stripe expires the session on its own, and
    create_checkout hands the same live session back on a retry), so this
    only records the funnel drop-off."""
    if payment.status != "PENDING":
        return
    record_funnel_event(
        db, "checkout_cancelled", payment.listing_id, party_id=payment.party_id, payment_id=payment.id,
        correlation_id=correlation_id,
    )
    db.commit()


def payment_refund_summary(payment: ListingFeePayment) -> dict:
    """What the host sees about refunds on their fee: the confirmed refunded
    amount, whether the whole fee came back, and the latest refund's state."""
    refunds = sorted(payment.refunds, key=lambda r: r.created_at or datetime.min.replace(tzinfo=timezone.utc))
    refunded = _round2(sum(float(r.amount) for r in refunds if r.status in ("PARTIALLY_REFUNDED", "REFUNDED")))
    fully_refunded = any(r.status == "REFUNDED" for r in refunds) or (
        payment.status == "SUCCEEDED" and refunded >= _round2(float(payment.amount)) > 0
    )
    latest = refunds[-1] if refunds else None
    credit_notes = [r.credit_note_number for r in refunds if r.credit_note_number]
    return {
        "refunded_amount": refunded,
        "fully_refunded": fully_refunded,
        "refund_status": latest.status if latest else None,
        "refund_id": latest.id if latest else None,
        "refunded_at": latest.completed_at if latest else None,
        "credit_note_number": credit_notes[-1] if credit_notes else None,
    }


def latest_listing_fee_payment(db: Session, listing_id: str) -> ListingFeePayment | None:
    """The payment that decides what the fee screen shows: a live paid one
    wins, otherwise the most recent attempt of any status."""
    payments = db.scalars(
        select(ListingFeePayment)
        .where(ListingFeePayment.listing_id == listing_id)
        .order_by(ListingFeePayment.created_at.desc(), ListingFeePayment.id.desc())
    ).all()
    for payment in payments:
        if payment.status == "SUCCEEDED" and not payment_refund_summary(payment)["fully_refunded"]:
            return payment
    return payments[0] if payments else None


def _complete_payment_success(db: Session, payment: ListingFeePayment, *, correlation_id: str = "") -> None:
    # The webhook and the host's return trip can both get here at once -- lock
    # the row so only one of them records the success and notifies.
    db.refresh(payment, with_for_update=True)
    if payment.status == "SUCCEEDED":
        db.commit()
        # A redelivered event finishes a publish an earlier attempt didn't
        # get to (a no-op once the listing is live).
        _publish_approved_listing_after_fee(db, payment, correlation_id=correlation_id)
        return
    payment.status = "SUCCEEDED"
    payment.paid_at = datetime.now(timezone.utc)
    if settings.listing_fee_auto_refund_after_hours > 0:
        payment.recovery_deadline_at = payment.paid_at + timedelta(hours=settings.listing_fee_auto_refund_after_hours)
    db.commit()

    log_audit_event(db, None, "listing_fee.paid", "listing_fee_payment", str(payment.id), correlation_id)
    emit_event(
        db, "listing_fee.paid", "listing_fee_payment", str(payment.id),
        {"listingId": payment.listing_id, "amount": float(payment.amount), "currency": payment.currency},
        correlation_id=correlation_id, previous_state="PENDING", new_state="SUCCEEDED",
    )
    record_funnel_event(
        db, "checkout_completed", payment.listing_id, party_id=payment.party_id, payment_id=payment.id,
        payload={"amount": float(payment.amount), "currency": payment.currency}, correlation_id=correlation_id,
    )
    db.commit()

    # The payment is already committed as SUCCEEDED; a receipt render/storage
    # failure must not also swallow the lister's notification (the receipt is
    # created lazily on first download instead).
    try:
        get_or_create_listing_fee_receipt(db, payment)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("listing_fee: receipt generation failed (payment_id=%s)", payment.id)

    # Best-effort too: a failed notification must not stop the listing going live.
    try:
        notif_crud.notify_user_by_party(
            db, payment.party_id,
            title="Listing Fee paid",
            message=f"We received your Listing Fee payment of {payment.currency} {payment.amount:.2f}.",
            notification_type="listing_fee.paid",
            related_entity_type="listing_fee_payment", related_entity_id=str(payment.id),
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("listing_fee: paid notification failed (payment_id=%s)", payment.id)

    _publish_approved_listing_after_fee(db, payment, correlation_id=correlation_id)


def _publish_approved_listing_after_fee(db: Session, payment: ListingFeePayment, *, correlation_id: str = "") -> None:
    """The fee is the last step: the listing is already approved (automatically
    after every verification passed, or by an admin in a review market), so
    once it's paid the listing goes live on its own
    (system-attributed, same publish_listing path an admin's click uses).
    Only fires for an APPROVED listing -- never lifts a suspension/quarantine,
    and is a no-op if it's already published. A failure here never undoes the
    payment that already succeeded; an admin can still publish manually."""
    from app.crud.leasing import _get_system_actor
    from app.crud.listing import publish_listing
    from app.models.listing import Listing

    # Locked and re-read: the webhook and the host's return trip can both get
    # here for the same payment, and only one of them may publish.
    listing = db.scalar(
        select(Listing).where(Listing.id == payment.listing_id).with_for_update().execution_options(populate_existing=True)
    )
    if listing is None or listing.state != "APPROVED" or refund_pending(db, listing.id):
        db.commit()  # release the lock
        return
    # An edit made during checkout is not covered by the earlier approval.
    draft = listing.current_draft_version
    if draft is not None and draft.approval_status != "APPROVED" and get_policy(
        listing.market_release, "publication.requires_approval",
    ):
        listing.state = "REVIEW"
        draft.approval_status = "UNDER_REVIEW"
        draft.submitted_at = datetime.now(timezone.utc)
        notif_crud.notify_all_admins(
            db, title="Paid listing edited -- review needed",
            message=f'"{listing.name}" was edited after approval and needs review before it can go live.',
            notification_type="listing.submitted", related_entity_type="listing", related_entity_id=listing.id,
        )
        db.commit()
        _notify_paid_but_not_published(db, payment, listing, "Your changes need to be reviewed first.")
        return
    # The checks checkout required are repeated on what is about to go live.
    blockers = listing_fee_checkout_blockers(db, listing)
    if blockers:
        db.commit()
        _notify_paid_but_not_published(db, payment, listing, "; ".join(blockers) + ".")
        return
    try:
        # "Zoiko Automation" -- self-healing system actor, always available.
        publish_listing(db, listing, _get_system_actor(db))
    except HTTPException as exc:
        logger.warning("listing_fee: auto-publish after payment skipped (listing_id=%s): %s", listing.id, exc.detail)
        db.commit()  # release the listing lock -- publish raises before changing anything
        _notify_paid_but_not_published(db, payment, listing, str(exc.detail))
        return
    log_audit_event(
        db, None, "listing.publish", "listing", listing.id, correlation_id, reason="listing_fee_paid",
        before_state="APPROVED", after_state=listing.state,
    )
    emit_event(
        db, "listing.published", "listing", listing.id, {"listing_version_id": listing.current_public_version_id},
        correlation_id=correlation_id, idempotency_key=f"listing.published:{listing.id}:fee:{payment.id}",
    )
    from app.crud.listing import notify_listing_auto_published

    notify_listing_auto_published(db, listing)
    db.commit()


def _notify_paid_but_not_published(db: Session, payment: ListingFeePayment, listing: Listing, reason: str) -> None:
    """Tells the host, and the super admins who can refund, that a paid listing
    could not be published. Once per listing -- publish_paid_listings retries
    every hour and must not repeat it."""
    notification_type = "listing_fee.publish_blocked"
    already_told = db.scalar(
        select(Notification.id)
        .where(Notification.notification_type == notification_type, Notification.related_entity_id == listing.id)
        .limit(1)
    )
    if already_told is not None:
        return
    try:
        notif_crud.notify_user_by_party(
            db, payment.party_id,
            title="Payment received -- your listing isn't live yet",
            message=f'We received your Listing Fee, but "{listing.name}" can\'t be published yet. {reason} '
                    "It will be published automatically once this is fixed, and you won't be charged again.",
            notification_type=notification_type, related_entity_type="listing", related_entity_id=listing.id,
        )
        notif_crud.notify_all_super_admins(
            db,
            title="Paid listing could not be published",
            message=f'"{listing.name}" paid the Listing Fee but publishing was refused. {reason} '
                    "Refund the fee if this can't be fixed.",
            notification_type=notification_type, related_entity_type="listing", related_entity_id=listing.id,
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("listing_fee: publish-blocked notification failed (listing_id=%s)", listing.id)


def refund_pending(db: Session, listing_id: str) -> bool:
    """A refund of the whole fee is on its way -- publication must wait for it."""
    payments = db.scalars(
        select(ListingFeePayment).where(
            ListingFeePayment.listing_id == listing_id, ListingFeePayment.status == "SUCCEEDED",
        )
    ).all()
    for payment in payments:
        underway = sum(_round2(r.amount) for r in list_listing_fee_refunds_for_payment(db, payment.id)
                       if r.status in ("REQUESTED", "PROCESSING"))
        if underway and underway >= _round2(float(payment.amount)):
            return True
    return False


def start_listing_period(db: Session, listing: Listing) -> None:
    """Called as a listing goes public: the paid (or waived) period starts
    now, once. Caller commits."""
    now = datetime.now(timezone.utc)
    payments = db.scalars(
        select(ListingFeePayment).where(
            ListingFeePayment.listing_id == listing.id, ListingFeePayment.status == "SUCCEEDED",
            ListingFeePayment.service_started_at.is_(None),
        )
    ).all()
    waivers = db.scalars(
        select(ListingFeeWaiver).where(
            ListingFeeWaiver.listing_id == listing.id, ListingFeeWaiver.service_started_at.is_(None),
            ListingFeeWaiver.revoked_at.is_(None),
        )
    ).all()
    for grant in [*payments, *waivers]:
        days = grant.quote.duration_days if isinstance(grant, ListingFeePayment) else grant.duration_days
        grant.service_started_at = now
        grant.expires_at = now + timedelta(days=days) if days else None


def expire_listing_periods(db: Session) -> int:
    """Takes listings whose paid period has ended off the site. They stay
    approved, so the host can pay again; nothing renews by itself."""
    now = datetime.now(timezone.utc)
    ids: set[str] = set()
    for model in (ListingFeePayment, ListingFeeWaiver):
        ids.update(db.scalars(
            select(model.listing_id).join(Listing, Listing.id == model.listing_id)
            .where(model.expires_at <= now, Listing.state.in_(("PUBLISHED", "PAUSED")))
        ))
    expired = 0
    for listing_id in ids:
        if listing_fee_is_paid(db, listing_id):
            continue  # a later payment or waiver still covers it
        listing = db.get(Listing, listing_id)
        before = listing.state
        listing.state = "APPROVED"
        listing.paused_at = None
        log_audit_event(db, None, "listing.period_expired", "listing", listing.id, reason="listing_fee_period_ended",
                        before_state=before, after_state="APPROVED")
        notif_crud.notify_user_by_party(
            db, listing.party_id, title="Your listing period has ended",
            message=f'"{listing.name}" is no longer public. Pay the Listing Fee again from My Listings to relist it.',
            notification_type="listing_fee.expired", related_entity_type="listing", related_entity_id=listing.id,
        )
        db.commit()
        expired += 1
    return expired


def _undelivered_payments(db: Session, *where) -> list[ListingFeePayment]:
    """Succeeded payments (made since deadlines were recorded) whose listing
    has never gone public on them."""
    return list(db.scalars(
        select(ListingFeePayment).join(Listing, Listing.id == ListingFeePayment.listing_id)
        .where(
            ListingFeePayment.status == "SUCCEEDED", ListingFeePayment.service_started_at.is_(None),
            ListingFeePayment.recovery_deadline_at.is_not(None),
            or_(ListingFeePayment.dispute_status.is_(None), ListingFeePayment.dispute_status == "WON"),
            Listing.state.in_(("APPROVED", "REVIEW")), *where,
        )
    ))


def alert_stuck_payments(db: Session) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=settings.listing_fee_stuck_alert_minutes)
    stuck = [
        p for p in _undelivered_payments(db, ListingFeePayment.paid_at <= cutoff)
        if not list_listing_fee_refunds_for_payment(db, p.id)
    ]
    for payment in stuck:
        _notify_paid_but_not_published(
            db, payment, db.get(Listing, payment.listing_id), "Publishing has not completed.",
        )
    return len(stuck)


def refund_undelivered_payments(db: Session) -> int:
    """Full refund once the recovery window has passed. A payment that already
    has any refund is left for a person to look at."""
    from app.crud.leasing import _get_system_actor

    if settings.listing_fee_auto_refund_after_hours <= 0:
        return 0
    refunded = 0
    for payment in _undelivered_payments(db, ListingFeePayment.recovery_deadline_at <= datetime.now(timezone.utc)):
        try:
            listing = db.scalar(
                select(Listing).where(Listing.id == payment.listing_id)
                .with_for_update().execution_options(populate_existing=True)
            )
            if listing.state not in ("APPROVED", "REVIEW") or list_listing_fee_refunds_for_payment(db, payment.id):
                db.commit()
                continue
            request_refund(
                db, _get_system_actor(db), payment,
                ListingFeeRefundCreate(
                    amount=float(payment.amount), reason="Listing could not be published in time",
                    idempotency_key=f"auto-undelivered:{payment.id}",
                ),
                correlation_id="job:refund_undelivered_payments",
            )
            notif_crud.notify_user_by_party(
                db, payment.party_id, title="We're refunding your Listing Fee",
                message=f'We couldn\'t publish "{listing.name}" in time, so your Listing Fee is being refunded in full.',
                notification_type="listing_fee.auto_refund", related_entity_type="listing",
                related_entity_id=listing.id,
            )
            db.commit()
            refunded += 1
        except Exception:
            db.rollback()
            logger.exception("listing_fee: automatic refund failed (payment_id=%s)", payment.id)
    return refunded


def _waiver_grant(listing: Listing, waiver_id: int) -> SimpleNamespace:
    """What the publish step needs from a payment, for a waived listing."""
    return SimpleNamespace(id=f"waiver-{waiver_id}", listing_id=listing.id, party_id=listing.party_id)


def grant_waiver(db: Session, admin: AdminUser, listing: Listing, *, reason: str, duration_days: int | None,
                 correlation_id: str = "") -> ListingFeeWaiver:
    """Records that this listing owes no fee, then publishes it if it was only
    waiting for payment."""
    if listing_fee_is_paid(db, listing.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "This listing already has a paid or waived fee")
    waiver = ListingFeeWaiver(
        listing_id=listing.id, reason=reason, duration_days=duration_days, granted_by_admin_id=admin.id,
    )
    db.add(waiver)
    db.commit()
    log_audit_event(db, admin, "listing_fee.waived", "listing", listing.id, correlation_id, reason=reason)
    if listing.state == "PUBLISHED":
        start_listing_period(db, listing)
    db.commit()
    _publish_approved_listing_after_fee(db, _waiver_grant(listing, waiver.id), correlation_id=correlation_id)
    db.refresh(waiver)
    return waiver


def publish_paid_listings(db: Session) -> int:
    """Publication recovery: a listing that has paid its fee but is still
    APPROVED (publishing was refused or failed at payment time) is published
    as soon as nothing blocks it. Never charges again. Returns how many went
    live."""
    rows = db.execute(
        select(ListingFeePayment.id, ListingFeePayment.listing_id)
        .join(Listing, Listing.id == ListingFeePayment.listing_id)
        .where(ListingFeePayment.status == "SUCCEEDED", Listing.state == "APPROVED")
        .order_by(ListingFeePayment.id)
    ).all()
    published = 0
    for payment_id, listing_id in {listing_id: (pid, listing_id) for pid, listing_id in rows}.values():
        # A fully refunded or charged-back fee no longer counts.
        if not listing_fee_is_paid(db, listing_id):
            continue
        try:
            _publish_approved_listing_after_fee(
                db, db.get(ListingFeePayment, payment_id), correlation_id="job:publish_paid_listings",
            )
            if db.get(Listing, listing_id).state == "PUBLISHED":
                published += 1
        except Exception:
            db.rollback()
            logger.exception("listing_fee: publish retry failed (listing_id=%s)", listing_id)
    waived = db.execute(
        select(ListingFeeWaiver.id, ListingFeeWaiver.listing_id)
        .join(Listing, Listing.id == ListingFeeWaiver.listing_id)
        .where(Listing.state == "APPROVED")
    ).all()
    for waiver_id, listing_id in waived:
        if not listing_fee_is_paid(db, listing_id):
            continue
        _publish_approved_listing_after_fee(
            db, _waiver_grant(db.get(Listing, listing_id), waiver_id), correlation_id="job:publish_paid_listings",
        )
        if db.get(Listing, listing_id).state == "PUBLISHED":
            published += 1
    return published


def _complete_payment_failure(
    db: Session, payment: ListingFeePayment, message: str, *, correlation_id: str = "", notify: bool = True,
) -> None:
    db.refresh(payment, with_for_update=True)
    if payment.status != "PENDING":
        # Never overwrite a payment that already succeeded (or already failed).
        db.commit()
        return
    payment.status = "FAILED"
    payment.failed_at = datetime.now(timezone.utc)
    payment.failure_message = message
    db.commit()

    log_audit_event(
        db, None, "listing_fee.payment_failed", "listing_fee_payment", str(payment.id), correlation_id, reason=message,
    )
    emit_event(
        db, "listing_fee.payment_failed", "listing_fee_payment", str(payment.id),
        {"listingId": payment.listing_id}, correlation_id=correlation_id, previous_state="PENDING", new_state="FAILED",
    )
    record_funnel_event(
        db, "checkout_failed", payment.listing_id, party_id=payment.party_id, payment_id=payment.id,
        payload={"reason": message}, correlation_id=correlation_id,
    )
    db.commit()

    if not notify:
        return
    try:
        notif_crud.notify_user_by_party(
            db, payment.party_id,
            title="Listing Fee payment failed",
            message="Your Listing Fee payment did not go through. You can try again with the same or a different payment method.",
            notification_type="listing_fee.payment_failed",
            related_entity_type="listing_fee_payment", related_entity_id=str(payment.id),
        )
    except Exception:
        db.rollback()
        logger.exception("listing_fee: payment-failed notification failed (payment_id=%s)", payment.id)


# Real Stripe event types this module understands -> our own vocabulary --
# same "ignore anything else, never error" posture as
# crud/payment_provider.py:STRIPE_EVENT_TYPE_MAP.
STRIPE_EVENT_TYPE_MAP = {
    "payment_intent.succeeded": "PAYMENT_SUCCEEDED",
    "payment_intent.payment_failed": "PAYMENT_FAILED",
    "charge.refunded": "REFUND_SUCCEEDED",
    # The Checkout Session events, not the PaymentIntent ones above, are the
    # authoritative success/failure signal for a Stripe-hosted checkout --
    # provider_payment_intent_id is null until one of these backfills it
    # (see create_checkout_session's docstring for why), so a
    # payment_intent.succeeded/payment_failed for this same payment simply
    # won't find a matching row if it happens to arrive first; it becomes a
    # harmless, idempotent no-op once _complete_payment_success's own
    # already-SUCCEEDED guard is reached on any later, redundant delivery.
    "checkout.session.completed": "CHECKOUT_SESSION_COMPLETED",
    "checkout.session.async_payment_succeeded": "CHECKOUT_SESSION_COMPLETED",
    "checkout.session.async_payment_failed": "CHECKOUT_SESSION_ASYNC_PAYMENT_FAILED",
    # An abandoned hosted checkout -- without this the payment sat PENDING
    # forever.
    "checkout.session.expired": "CHECKOUT_SESSION_EXPIRED",
    # Bank chargebacks against a paid fee.
    "charge.dispute.created": "DISPUTE_OPENED",
    "charge.dispute.closed": "DISPUTE_CLOSED",
    # A refund can fail after Stripe accepted it (e.g. the card was closed) --
    # without these it stayed PROCESSING forever and blocked a retry.
    "charge.refund.updated": "REFUND_UPDATED",
    "refund.updated": "REFUND_UPDATED",
    "refund.failed": "REFUND_UPDATED",
}


def ingest_stripe_webhook_event(db: Session, event, *, correlation_id: str = "") -> None:
    """Maps a real, already signature-verified Stripe Event for the Listing
    Fee domain. Idempotent via ListingFeeProviderEvent's unique
    provider_event_id -- a replayed webhook loses the IntegrityError race and
    is treated as already-processed, same SAVEPOINT idiom as
    crud/payment_provider.py:ingest_provider_callback."""
    event_type = STRIPE_EVENT_TYPE_MAP.get(event["type"])
    if event_type is None:
        return

    provider_event_id = event["id"]
    stripe_object = event["data"]["object"]

    try:
        with db.begin_nested():
            db.add(ListingFeeProviderEvent(
                provider_event_id=provider_event_id, event_type=event_type,
                processed_at=datetime.now(timezone.utc),
            ))
            db.flush()
    except IntegrityError:
        return  # already-seen event id -- idempotent no-op

    try:
        _handle_stripe_event(db, event_type, stripe_object, provider_event_id, correlation_id=correlation_id)
    except Exception:
        # The handlers commit as they go, which also commits the event row
        # above -- un-record it so Stripe's retry (after our 500) is processed
        # rather than skipped as a duplicate. Every handler is safe to re-run.
        db.rollback()
        db.execute(delete(ListingFeeProviderEvent).where(ListingFeeProviderEvent.provider_event_id == provider_event_id))
        db.commit()
        raise


def _handle_stripe_event(
    db: Session, event_type: str, stripe_object, provider_event_id: str, *, correlation_id: str = "",
) -> None:
    if event_type in ("PAYMENT_SUCCEEDED", "PAYMENT_FAILED"):
        payment = db.scalar(
            select(ListingFeePayment).where(ListingFeePayment.provider_payment_intent_id == stripe_object["id"])
        )
        if not payment:
            return
        if event_type == "PAYMENT_SUCCEEDED":
            _complete_payment_success(db, payment, correlation_id=correlation_id)
        else:
            failure_message = (stripe_object.get("last_payment_error") or {}).get("message", "")
            _complete_payment_failure(db, payment, failure_message, correlation_id=correlation_id)
        return

    if event_type == "REFUND_SUCCEEDED":
        # charge.refunded carries a Charge (ch_...), not a PaymentIntent --
        # the payment is found through the Charge's own payment_intent.
        payment_intent_id = stripe_object.get("payment_intent")
        if not payment_intent_id:
            return
        payment = db.scalar(
            select(ListingFeePayment).where(ListingFeePayment.provider_payment_intent_id == payment_intent_id)
        )
        if not payment:
            return
        # amount_refunded is the Charge's cumulative total across every refund.
        refunded_total = stripe_client.from_minor_units(stripe_object.get("amount_refunded", 0), payment.currency)
        _apply_refund_confirmation(db, payment, refunded_total, correlation_id=correlation_id)
        _record_refund_issued_outside_the_app(
            db, payment, refunded_total, provider_event_id=provider_event_id, correlation_id=correlation_id,
        )
        return

    if event_type == "REFUND_UPDATED":
        # stripe_object is the Refund itself (re_...).
        apply_refund_status_from_provider(
            db, stripe_object.get("id") or "", str(stripe_object.get("status") or ""),
            failure_reason=str(stripe_object.get("failure_reason") or ""), correlation_id=correlation_id,
        )
        return

    if event_type in ("DISPUTE_OPENED", "DISPUTE_CLOSED"):
        # A Dispute object carries its own payment_intent (and charge).
        payment_intent_id = stripe_object.get("payment_intent")
        payment = payment_intent_id and db.scalar(
            select(ListingFeePayment).where(ListingFeePayment.provider_payment_intent_id == payment_intent_id)
        )
        if not payment:
            return
        _apply_dispute_event(db, payment, stripe_object, opened=event_type == "DISPUTE_OPENED", correlation_id=correlation_id)
        return

    if event_type in ("CHECKOUT_SESSION_COMPLETED", "CHECKOUT_SESSION_ASYNC_PAYMENT_FAILED", "CHECKOUT_SESSION_EXPIRED"):
        # stripe_object here is the Checkout Session itself, not a
        # PaymentIntent -- looked up by the id create_checkout stored at
        # checkout-creation time (provider_payment_intent_id is still null
        # at this point for a brand-new session).
        payment = db.scalar(
            select(ListingFeePayment).where(ListingFeePayment.provider_checkout_session_id == stripe_object["id"])
        )
        if not payment:
            return
        if event_type == "CHECKOUT_SESSION_ASYNC_PAYMENT_FAILED":
            _complete_payment_failure(db, payment, "Your payment method could not be charged.", correlation_id=correlation_id)
            return
        if event_type == "CHECKOUT_SESSION_EXPIRED":
            if payment.status == "PENDING":
                _complete_payment_failure(
                    db, payment, CHECKOUT_EXPIRED_MESSAGE, correlation_id=correlation_id, notify=False,
                )
            return
        # CHECKOUT_SESSION_COMPLETED fires for both a synchronous method
        # (card -- payment_status is already "paid") and the *start* of an
        # async one (payment_status "unpaid", resolved later by
        # checkout.session.async_payment_succeeded, mapped to this same
        # internal type above) -- only the "paid" case is an actual success.
        if stripe_object.get("payment_status") == "paid":
            payment_intent_id = stripe_object.get("payment_intent")
            if payment_intent_id and not payment.provider_payment_intent_id:
                payment.provider_payment_intent_id = payment_intent_id
                db.commit()
            _complete_payment_success(db, payment, correlation_id=correlation_id)


def _record_refund_issued_outside_the_app(
    db: Session, payment: ListingFeePayment, provider_refunded_total: float, *, provider_event_id: str,
    correlation_id: str = "",
) -> None:
    """A refund issued straight from the Stripe dashboard never went through
    request_refund, so no PROCESSING row exists for it and it would stay
    invisible here. Once every app-initiated refund is confirmed, any amount
    Stripe reports beyond what we've recorded becomes its own refund row,
    attributed to the system admin. Skipped while an app refund is still
    PROCESSING -- the gap can't be told apart from that refund then."""
    db.refresh(payment)
    if any(r.status in ("REQUESTED", "PROCESSING") for r in payment.refunds):
        return
    unrecorded = _round2(_round2(provider_refunded_total) - _confirmed_refund_total(payment))
    if unrecorded <= 0:
        return

    from app.crud.payment_provider import get_system_admin

    try:
        system_admin = get_system_admin(db)
    except HTTPException:
        logger.error(
            "listing_fee: %s %.2f refunded in Stripe for payment %s but no system admin exists to record it",
            payment.currency, unrecorded, payment.id,
        )
        return

    refund = ListingFeeRefund(
        payment_id=payment.id, amount=unrecorded, currency=payment.currency,
        reason="Refunded directly in the Stripe dashboard", idempotency_key=f"stripe_dashboard:{provider_event_id}",
        requested_by_admin_id=system_admin.id, status="PROCESSING",
    )
    db.add(refund)
    db.commit()
    log_audit_event(
        db, system_admin, "listing_fee.refund_recorded_from_provider", "listing_fee_refund", str(refund.id),
        correlation_id, reason=refund.reason,
    )
    db.commit()
    _apply_refund_confirmation(db, payment, provider_refunded_total, refund=refund, correlation_id=correlation_id)


def _apply_dispute_event(
    db: Session, payment: ListingFeePayment, dispute: dict, *, opened: bool, correlation_id: str = "",
) -> None:
    """charge.dispute.created -> OPEN; charge.dispute.closed -> WON or LOST
    from Stripe's own final status (warning_closed -- an inquiry that never
    became a chargeback -- counts as WON). Does not unpublish a live
    listing; it only stops the fee satisfying the publication gate."""
    if opened:
        new_status = "OPEN"
    else:
        new_status = "LOST" if dispute.get("status") == "lost" else "WON"
    if payment.dispute_status == new_status and payment.provider_dispute_id == dispute.get("id"):
        return
    # Stripe doesn't guarantee delivery order: a "created" arriving after this
    # same dispute already closed must not reopen it.
    if opened and payment.provider_dispute_id == dispute.get("id") and payment.dispute_status in ("WON", "LOST"):
        return

    previous_status = payment.dispute_status
    payment.dispute_status = new_status
    payment.provider_dispute_id = dispute.get("id")
    if opened:
        payment.disputed_at = datetime.now(timezone.utc)
    db.commit()

    log_audit_event(
        db, None, f"listing_fee.dispute_{new_status.lower()}", "listing_fee_payment", str(payment.id), correlation_id,
        reason=dispute.get("reason", ""), after_state=new_status,
    )
    emit_event(
        db, f"listing_fee.dispute_{new_status.lower()}", "listing_fee_payment", str(payment.id),
        {"listingId": payment.listing_id, "providerDisputeId": dispute.get("id"), "reason": dispute.get("reason", "")},
        correlation_id=correlation_id, previous_state=previous_status or "NONE", new_state=new_status,
    )
    db.commit()

    # Zoiko is the merchant for the Listing Fee: a chargeback is Zoiko's to
    # answer in the Stripe Dashboard before the bank's deadline, or it's lost
    # by default -- so every super admin is told the moment it opens.
    amount = f"{payment.currency} {float(payment.amount):.2f}"
    if new_status == "OPEN":
        due_by = ""
        evidence_details = dispute.get("evidence_details") or {}
        if evidence_details.get("due_by"):
            due_by = " Respond by " + datetime.fromtimestamp(int(evidence_details["due_by"]), tz=timezone.utc).strftime("%d %b %Y") + "."
        title, message = "Listing Fee chargeback opened", (
            f"A host's bank disputed the {amount} Listing Fee for listing {payment.listing_id} "
            f"(reason: {dispute.get('reason') or 'not given'}). Respond with evidence in the Stripe Dashboard "
            f"(dispute {dispute.get('id') or ''}).{due_by}"
        )
    else:
        title, message = f"Listing Fee chargeback {new_status.lower()}", (
            f"The dispute on the {amount} Listing Fee for listing {payment.listing_id} closed -- "
            + ("the bank returned the money to the host; the fee no longer counts as paid." if new_status == "LOST"
               else "the payment stands.")
        )
    notif_crud.notify_all_super_admins(
        db, title=title, message=message[:2000], notification_type=f"listing_fee.dispute_{new_status.lower()}",
        related_entity_type="listing_fee_payment", related_entity_id=str(payment.id),
    )


def get_or_create_listing_fee_receipt(db: Session, payment: ListingFeePayment) -> ListingFeeReceipt:
    """Idempotent, render-once-then-persist -- same discipline as
    crud/finance.py:get_or_create_payment_receipt. ListingFeeReceipt.payment_id
    being DB-unique is the real guarantee against a concurrent double-render."""
    if payment.receipt is not None:
        return payment.receipt

    from app.crud.document_sequence import next_document_number

    quote = payment.quote
    snapshot = quote.policy_snapshot or {}
    tax_rate = float(snapshot.get("tax_rate", 0.0))

    try:
        with db.begin_nested():
            # Taken from the gap-free receipt series in this same savepoint, so
            # a number is only ever consumed by a receipt that's actually saved.
            # (Receipts issued before this series existed keep their LF-RCPT-
            # numbers -- a document's number never changes.)
            receipt_number = f"ZR-LF-{next_document_number(db, 'listing_fee_receipt'):08d}"
            pdf_bytes = _generate_listing_fee_receipt_pdf(
                payment, receipt_number, legal_entity_name=snapshot.get("legal_entity_name", "Zoiko Rooms"),
                tax_registration_number=snapshot.get("tax_registration_number", ""),
                billing_entity=snapshot.get("billing_entity"),
            )
            storage_ref, content_hash = save_listing_fee_receipt_document(db, pdf_bytes)
            receipt = ListingFeeReceipt(
                payment_id=payment.id, receipt_number=receipt_number,
                legal_entity_name=snapshot.get("legal_entity_name", "Zoiko Rooms"),
                tax_registration_number=snapshot.get("tax_registration_number", ""),
                amount=quote.amount, tax_rate=tax_rate, tax_amount=quote.tax_amount,
                total_amount=quote.total_amount, currency=quote.currency,
                content_hash=content_hash, storage_ref=storage_ref,
            )
            db.add(receipt)
            db.flush()
    except IntegrityError:
        return db.scalar(select(ListingFeeReceipt).where(ListingFeeReceipt.payment_id == payment.id))
    db.commit()
    db.refresh(receipt)
    return receipt


def _fee_seller(legal_entity_name: str, tax_registration_number: str, billing_entity: dict | None):
    """ZR-PAY-CFG-001 Section 7: the legally required company details, from
    the Billing Entity Registry snapshot frozen at quote time."""
    from app.services.listing_fee_documents import Party as DocParty

    entity = billing_entity or {}
    lines = []
    if entity.get("registered_address"):
        lines.append(entity["registered_address"])
    if entity.get("company_registration_number"):
        lines.append(f"Company no. {entity['company_registration_number']}")
    if tax_registration_number:
        lines.append(f"{entity.get('tax_registration_type') or 'Tax'} no. {tax_registration_number}")
    return DocParty(name=legal_entity_name, lines=lines)


def _fee_customer(payment: ListingFeePayment):
    from app.crud.user import get_user_by_party_id
    from app.services.listing_fee_documents import Party as DocParty

    user = get_user_by_party_id(object_session(payment), payment.party_id)
    lines = [user.email] if user and user.email else []
    if payment.billing_country:
        lines.append(f"Billing country: {payment.billing_country}")
    return DocParty(name=(user.full_name if user and user.full_name else f"Account #{payment.party_id}"), lines=lines)


def _tax_label(snapshot: dict) -> str:
    kind = (snapshot.get("billing_entity") or {}).get("tax_registration_type") or "Tax"
    rate = float(snapshot.get("tax_rate", 0.0)) * 100
    return f"{kind} at {rate:g}%" + (" (included in price)" if snapshot.get("tax_behavior") == "INCLUSIVE" else "")


def _fee_notes(snapshot: dict) -> list[str]:
    notes = []
    if snapshot.get("disclosure_text"):
        notes.append(snapshot["disclosure_text"])
    notes.append("This fee is payable to Zoiko Rooms for publishing this listing. It is separate from rent, "
                 "deposits and any other payment between host and renter.")
    if snapshot.get("refund_eligible"):
        days = snapshot.get("refund_window_days")
        notes.append(f"Refundable within {days} days of payment under the listing fee terms." if days
                     else "Refundable under the listing fee terms.")
    else:
        notes.append("This fee is non-refundable except where required by law.")
    return notes


def _generate_listing_fee_receipt_pdf(
    payment: ListingFeePayment, receipt_number: str, *, legal_entity_name: str, tax_registration_number: str,
    billing_entity: dict | None = None,
) -> bytes:
    """ZR-PAY-002 Section 8.5's minimum receipt/invoice data, laid out in the
    house style (services/listing_fee_documents.py)."""
    from app.services.listing_fee_documents import FeeDocument, LineItem, render_fee_document_pdf

    quote = payment.quote
    snapshot = quote.policy_snapshot or {}
    listing = payment.listing
    listing_name = listing.name if listing else payment.listing_id
    details = [
        ("Receipt no.", receipt_number),
        ("Payment ref.", f"#{payment.id}"),
        ("Date paid", f"{(payment.paid_at or datetime.now(timezone.utc)):%d %b %Y}"),
        ("Paid with", "Card · Stripe secure checkout"),
        ("Listing", listing_name),
        ("Listing ID", payment.listing_id),
    ]
    if listing and listing.location:
        details.append(("Property", listing.location))
    details.append(("Market", f"{snapshot.get('market') or '-'} · price book v{snapshot.get('price_book_version', '-')}"))
    if payment.provider_payment_intent_id:
        details.append(("Provider ref.", payment.provider_payment_intent_id))
    return render_fee_document_pdf(FeeDocument(
        kind="RECEIPT", number=receipt_number, issued_at=payment.paid_at or datetime.now(timezone.utc),
        currency=quote.currency, seller=_fee_seller(legal_entity_name, tax_registration_number, billing_entity),
        customer=_fee_customer(payment), details=details,
        items=[LineItem("Listing Fee", f'Publishing "{listing_name}" on Zoiko Rooms', float(quote.amount))],
        net_amount=float(quote.amount), tax_label=_tax_label(snapshot), tax_amount=float(quote.tax_amount),
        total_amount=float(quote.total_amount), status_label="Paid", notes=_fee_notes(snapshot),
    ))


def request_refund(
    db: Session, admin: AdminUser, payment: ListingFeePayment, data, *, correlation_id: str = "",
) -> ListingFeeRefund:
    """ZR-PAY-002 Section 8.4/11: a restricted admin action gated at the
    route level (see api/routes/listing_fees.py). Unlike
    crud/finance.py:request_refund's own request/decide split, a restricted
    admin's request here is the decision -- there is no separate custodied-
    funds business judgment to make about Zoiko's own direct charge. Get-or-
    create by idempotency key, same retried-request guard."""
    existing = db.scalar(select(ListingFeeRefund).where(ListingFeeRefund.idempotency_key == data.idempotency_key))
    if existing:
        if existing.payment_id != payment.id or _round2(existing.amount) != _round2(data.amount):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "This idempotency key was already used for a different refund request",
            )
        return existing

    if payment.status != "SUCCEEDED":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a succeeded payment can be refunded")
    if payment.dispute_status in ("OPEN", "LOST"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This payment has a chargeback -- the bank has already pulled the money back, so it can't be refunded too",
        )
    already_refunded = sum(
        _round2(r.amount) for r in payment.refunds
        if r.status in ("REQUESTED", "PROCESSING", "PARTIALLY_REFUNDED", "REFUNDED")
    )
    if _round2(data.amount) > _round2(float(payment.amount)) - already_refunded:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Refund amount exceeds the amount still refundable")

    try:
        with db.begin_nested():
            refund = ListingFeeRefund(
                payment_id=payment.id, amount=data.amount, currency=payment.currency, reason=data.reason,
                idempotency_key=data.idempotency_key, requested_by_admin_id=admin.id, status="REQUESTED",
            )
            db.add(refund)
            db.flush()
    except IntegrityError:
        # Same concurrent-retry backstop as create_checkout's own SAVEPOINT
        # -- a second request with this idempotency_key won the DB race.
        winner = db.scalar(select(ListingFeeRefund).where(ListingFeeRefund.idempotency_key == data.idempotency_key))
        if winner:
            return winner
        raise
    db.commit()
    db.refresh(refund)

    log_audit_event(
        db, admin, "listing_fee.refund_requested", "listing_fee_refund", str(refund.id), correlation_id,
        reason=data.reason, after_state="REQUESTED",
    )
    emit_event(
        db, "listing_fee.refund_requested", "listing_fee_refund", str(refund.id),
        {"paymentId": payment.id, "amount": float(data.amount)}, correlation_id=correlation_id,
        actor_kind="admin", actor_id=str(admin.id),
    )
    db.commit()

    try:
        provider_refund_id = stripe_client.create_refund(
            payment_intent_id=payment.provider_payment_intent_id, amount=float(data.amount), currency=payment.currency,
            metadata={"domain": "listing_fee", "listing_fee_refund_id": str(refund.id)},
            idempotency_key=f"listing_fee_refund:{data.idempotency_key}",
        )
    except Exception as exc:
        if stripe_client.is_ambiguous_error(exc):
            # A timeout or Stripe 5xx: the refund may already exist. Marking it
            # FAILED would invite a retry under a new key -- a second refund.
            # It stays REQUESTED and reconcile_processing_refunds settles it.
            logger.warning("listing_fee: refund %s outcome unknown, will reconcile: %s", refund.id, exc)
            refund.failure_message = "Waiting for the payment provider to confirm this refund."
            db.commit()
            db.refresh(refund)
            return refund
        # ZR-PAY-002 Section 8.4: REFUND_FAILED -- 'Route to controlled
        # retry/support process; retain provider error internally.' The
        # refund row itself must reach a terminal state, never stay stuck
        # at REQUESTED with an unhandled exception leaking gateway
        # diagnostics to the caller.
        refund.status = "FAILED"
        refund.failure_message = str(exc)
        db.commit()
        db.refresh(refund)

        log_audit_event(
            db, admin, "listing_fee.refund_failed", "listing_fee_refund", str(refund.id), correlation_id,
            reason=str(exc),
        )
        emit_event(
            db, "listing_fee.refund_failed", "listing_fee_refund", str(refund.id),
            {"paymentId": payment.id}, correlation_id=correlation_id, new_state="FAILED",
        )
        db.commit()
        return refund

    refund.provider_refund_id = provider_refund_id
    refund.status = "PROCESSING"
    db.commit()
    db.refresh(refund)

    if not stripe_client.is_configured():
        _apply_refund_confirmation(
            db, payment, _confirmed_refund_total(payment) + _round2(data.amount), refund=refund,
            correlation_id=correlation_id,
        )
        db.refresh(refund)

    return refund


def _confirmed_refund_total(payment: ListingFeePayment) -> float:
    return sum(_round2(r.amount) for r in payment.refunds if r.status in ("PARTIALLY_REFUNDED", "REFUNDED"))


def _apply_refund_confirmation(
    db: Session, payment: ListingFeePayment, provider_refunded_total: float, refund: ListingFeeRefund | None = None,
    *, correlation_id: str = "",
) -> None:
    """Confirms PROCESSING refunds, oldest first, up to the payment's
    cumulative refunded total as the provider reports it (a Charge's
    amount_refunded), and notifies the lister -- ZR-PAY-002 Section 8.4:
    'Show amount and provider-confirmed status.' Each confirmed refund is
    REFUNDED once the running total covers the whole fee, otherwise
    PARTIALLY_REFUNDED. `refund` narrows it to that one row (the synchronous
    simulated path). A replayed or stale event confirms nothing new."""
    candidates = [refund] if refund is not None else sorted(
        (r for r in payment.refunds if r.status == "PROCESSING"), key=lambda r: r.created_at,
    )
    confirmed_total = _confirmed_refund_total(payment)
    provider_total = _round2(provider_refunded_total)
    payment_total = _round2(float(payment.amount))

    newly_confirmed: list[ListingFeeRefund] = []
    for target in candidates:
        if target.status != "PROCESSING":
            continue
        if _round2(confirmed_total + _round2(target.amount)) > provider_total:
            break
        confirmed_total = _round2(confirmed_total + _round2(target.amount))
        target.status = "REFUNDED" if confirmed_total >= payment_total else "PARTIALLY_REFUNDED"
        target.completed_at = datetime.now(timezone.utc)
        newly_confirmed.append(target)
    if not newly_confirmed:
        return
    db.commit()

    for target in newly_confirmed:
        log_audit_event(
            db, None, f"listing_fee.{target.status.lower()}", "listing_fee_refund", str(target.id), correlation_id,
            after_state=target.status,
        )
        emit_event(
            db, "listing_fee.refunded", "listing_fee_refund", str(target.id),
            {"paymentId": payment.id, "amount": float(target.amount)}, correlation_id=correlation_id,
            new_state=target.status,
        )
        db.commit()

        # The tax document reversing (part of) the receipt. Best-effort, same
        # posture as the receipt itself: the refund is already confirmed, and a
        # missing credit note is created on first download instead.
        try:
            issue_credit_note(db, target)
        except Exception:
            db.rollback()
            logger.exception("listing_fee: credit note generation failed (refund_id=%s)", target.id)

        notif_crud.notify_user_by_party(
            db, payment.party_id,
            title="Listing Fee refunded",
            message=f"{payment.currency} {float(target.amount):.2f} of your Listing Fee has been refunded.",
            notification_type="listing_fee.refunded",
            related_entity_type="listing_fee_refund", related_entity_id=str(target.id),
        )


def issue_credit_note(db: Session, refund: ListingFeeRefund) -> ListingFeeRefund:
    """The credit note for a confirmed refund -- idempotent. Numbered from the
    gap-free credit note series; references the original receipt and splits
    the refunded amount into fee and tax in the same proportion the receipt
    charged them (the fee total already includes any tax)."""
    from app.core.listing_fee_receipt_documents import save_listing_fee_receipt_document
    from app.crud.document_sequence import next_document_number

    if refund.credit_note_number:
        return refund
    if refund.status not in ("PARTIALLY_REFUNDED", "REFUNDED"):
        raise HTTPException(status.HTTP_409_CONFLICT, "A credit note is only issued for a confirmed refund")
    payment = refund.payment
    receipt = get_or_create_listing_fee_receipt(db, payment)
    quote = payment.quote
    total = _round2(float(quote.total_amount))
    refunded = _round2(float(refund.amount))
    tax_part = _round2(refunded * float(quote.tax_amount) / total) if total else 0.0

    with db.begin_nested():
        number = f"ZR-CN-{next_document_number(db, 'listing_fee_credit_note'):08d}"
        pdf_bytes = _generate_listing_fee_credit_note_pdf(
            refund, number, receipt_number=receipt.receipt_number, net_amount=_round2(refunded - tax_part),
            tax_amount=tax_part,
        )
        storage_ref, content_hash = save_listing_fee_receipt_document(db, pdf_bytes)
        refund.credit_note_number = number
        refund.credit_note_storage_ref = storage_ref
        refund.credit_note_content_hash = content_hash
        refund.credit_note_issued_at = datetime.now(timezone.utc)
        db.flush()
    db.commit()
    db.refresh(refund)
    return refund


def _generate_listing_fee_credit_note_pdf(
    refund: ListingFeeRefund, number: str, *, receipt_number: str, net_amount: float, tax_amount: float,
) -> bytes:
    from app.services.listing_fee_documents import FeeDocument, LineItem, render_fee_document_pdf

    payment = refund.payment
    snapshot = payment.quote.policy_snapshot or {}
    listing = payment.listing
    listing_name = listing.name if listing else payment.listing_id
    issued = refund.completed_at or datetime.now(timezone.utc)
    details = [
        ("Credit note no.", number),
        ("Original receipt", receipt_number),
        ("Date issued", f"{issued:%d %b %Y}"),
        ("Payment ref.", f"#{payment.id}"),
        ("Listing", listing_name),
        ("Listing ID", payment.listing_id),
    ]
    if refund.reason:
        details.append(("Reason", refund.reason[:160]))
    return render_fee_document_pdf(FeeDocument(
        kind="CREDIT_NOTE", number=number, issued_at=issued, currency=payment.currency,
        seller=_fee_seller(snapshot.get("legal_entity_name", "Zoiko Rooms"), snapshot.get("tax_registration_number", ""),
                           snapshot.get("billing_entity")),
        customer=_fee_customer(payment), details=details,
        items=[LineItem("Listing Fee refund", f"Credit against receipt {receipt_number}", net_amount)],
        net_amount=net_amount, tax_label=_tax_label(snapshot), tax_amount=tax_amount,
        total_amount=float(refund.amount),
        status_label="Refunded" if refund.status == "REFUNDED" else "Partly refunded",
        notes=["This credit note reverses the amount above of the Listing Fee receipt it references. "
               "The refund is returned to the original payment method."],
    ))


def apply_refund_status_from_provider(
    db: Session, provider_refund_id: str, provider_status: str, *, failure_reason: str = "", correlation_id: str = "",
) -> ListingFeeRefund | None:
    """A refund Stripe reports as failed or canceled -- sometimes days after
    accepting it. It becomes FAILED (so it no longer counts as refunded and
    can be retried), and super admins are told; if the host had already been
    told it was refunded, so are they. Other statuses need nothing here:
    charge.refunded confirms a successful one."""
    if not provider_refund_id or provider_status not in ("failed", "canceled"):
        return None
    refund = db.scalar(select(ListingFeeRefund).where(ListingFeeRefund.provider_refund_id == provider_refund_id))
    if refund is None or refund.status == "FAILED":
        return refund
    previous = refund.status
    refund.status = "FAILED"
    refund.failure_message = (failure_reason or f"The refund was {provider_status} by the bank")[:500]
    db.commit()
    db.refresh(refund)

    log_audit_event(
        db, None, "listing_fee.refund_failed", "listing_fee_refund", str(refund.id), correlation_id,
        reason=refund.failure_message, before_state=previous, after_state="FAILED",
    )
    emit_event(
        db, "listing_fee.refund_failed", "listing_fee_refund", str(refund.id),
        {"paymentId": refund.payment_id, "providerStatus": provider_status}, correlation_id=correlation_id,
        previous_state=previous, new_state="FAILED",
    )
    db.commit()

    payment = refund.payment
    amount = f"{refund.currency} {float(refund.amount):.2f}"
    notif_crud.notify_all_super_admins(
        db, title="Listing Fee refund failed",
        message=(
            f"The {amount} refund on the Listing Fee for listing {payment.listing_id} failed at the bank "
            f"({refund.failure_message}). It can be issued again from Payments."
            + (f" A credit note ({refund.credit_note_number}) was already issued for it -- correct it with Finance."
               if refund.credit_note_number else "")
        )[:2000],
        notification_type="listing_fee.refund_failed",
        related_entity_type="listing_fee_refund", related_entity_id=str(refund.id),
    )
    if previous in ("PARTIALLY_REFUNDED", "REFUNDED"):
        notif_crud.notify_user_by_party(
            db, payment.party_id, title="Listing Fee refund failed",
            message=f"The {amount} refund of your Listing Fee didn't go through at your bank. Zoiko will retry it.",
            notification_type="listing_fee.refund_failed",
            related_entity_type="listing_fee_refund", related_entity_id=str(refund.id),
        )
    return refund


# A refund still PROCESSING this long after it was sent is checked with
# Stripe directly -- in case its webhook never arrived.
REFUND_RECONCILE_AFTER = timedelta(hours=1)
# A refund left REQUESTED (its create call timed out) is looked up sooner --
# nothing has been confirmed to anyone yet.
REQUESTED_REFUND_RECONCILE_AFTER = timedelta(minutes=10)
# ...but only re-sent within this window -- after that an admin decides.
REQUESTED_REFUND_RESEND_WITHIN = timedelta(hours=24)


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _fail_unsent_refund(db: Session, refund: ListingFeeRefund) -> None:
    """A refund Stripe never received and that is no longer safe to send
    automatically -- FAILED, so an admin can issue it again if it's still owed."""
    refund.status = "FAILED"
    refund.failure_message = "Never reached the payment provider -- issue it again if it's still owed."
    db.commit()
    log_audit_event(
        db, None, "listing_fee.refund_failed", "listing_fee_refund", str(refund.id), "job:reconcile_refunds",
        reason=refund.failure_message, before_state="REQUESTED", after_state="FAILED",
    )
    db.commit()


def reconcile_processing_refunds(db: Session, *, now: datetime | None = None) -> int:
    """Hourly job (services/scheduled_jobs.py): settles every refund Stripe
    hasn't reported back on.

    - PROCESSING (webhook never arrived): succeeded confirms it (and issues its
      credit note), failed/canceled marks it FAILED.
    - REQUESTED (the create call timed out, so we don't know if Stripe made
      it): found again by its metadata and settled the same way; if Stripe has
      no such refund, it's created now under the same idempotency key.

    Afterwards any refund made straight in the Stripe dashboard on the same
    payment is recorded. Returns how many changed."""
    if not stripe_client.is_configured():
        return 0
    now = now or datetime.now(timezone.utc)
    stuck = db.scalars(
        select(ListingFeeRefund).where(or_(
            (ListingFeeRefund.status == "PROCESSING")
            & ListingFeeRefund.provider_refund_id.is_not(None)
            & (ListingFeeRefund.created_at <= now - REFUND_RECONCILE_AFTER),
            (ListingFeeRefund.status == "REQUESTED")
            & (ListingFeeRefund.created_at <= now - REQUESTED_REFUND_RECONCILE_AFTER),
        ))
    ).all()
    changed = 0
    for refund in stuck:
        try:
            if _reconcile_one_refund(db, refund, now):
                changed += 1
        except Exception:
            db.rollback()
            logger.exception("listing_fee: refund reconciliation failed (refund_id=%s)", refund.id)
    return changed


def _reconcile_one_refund(db: Session, refund: ListingFeeRefund, now: datetime) -> bool:
    payment = refund.payment
    moved = False
    if refund.status == "REQUESTED":
        state = stripe_client.find_refund_by_metadata(
            payment_intent_id=payment.provider_payment_intent_id, key="listing_fee_refund_id", value=str(refund.id),
        )
        if state is None:
            # Stripe never made it. Only send it now while the request is
            # fresh and still fits what's refundable -- an old one (or one an
            # admin has since covered another way) goes back to an admin.
            other_refunds = sum(
                _round2(r.amount) for r in payment.refunds
                if r.id != refund.id and r.status in ("REQUESTED", "PROCESSING", "PARTIALLY_REFUNDED", "REFUNDED")
            )
            too_old = refund.created_at is not None and _as_utc(refund.created_at) < now - REQUESTED_REFUND_RESEND_WITHIN
            # Stripe's own total catches a dashboard refund we haven't recorded
            # (it isn't recorded while this one is REQUESTED) -- if anything was
            # refunded that our rows don't explain, a person decides.
            refunded_minor = stripe_client.retrieve_amount_refunded(payment_intent_id=payment.provider_payment_intent_id)
            if refunded_minor is None:
                return False
            stripe_refunded = stripe_client.from_minor_units(refunded_minor, payment.currency)
            accounted = sum(
                _round2(r.amount) for r in payment.refunds
                if r.id != refund.id and r.status in ("PROCESSING", "PARTIALLY_REFUNDED", "REFUNDED")
            )
            unexplained = _round2(stripe_refunded) > _round2(accounted)
            if (
                too_old or unexplained
                or _round2(other_refunds + _round2(refund.amount)) > _round2(float(payment.amount))
                or _round2(stripe_refunded + _round2(refund.amount)) > _round2(float(payment.amount))
            ):
                _fail_unsent_refund(db, refund)
                return True
            # Same key, so a concurrent retry still can't produce two.
            refund_id = stripe_client.create_refund(
                payment_intent_id=payment.provider_payment_intent_id, amount=float(refund.amount),
                currency=payment.currency, metadata={"domain": "listing_fee", "listing_fee_refund_id": str(refund.id)},
                idempotency_key=f"listing_fee_refund:{refund.idempotency_key}",
            )
            state = stripe_client.retrieve_refund(refund_id=refund_id) or {"id": refund_id, "status": "pending"}
            state["id"] = refund_id
        refund.provider_refund_id = state["id"]
        refund.status = "PROCESSING"
        refund.failure_message = ""
        db.commit()
        moved = True
    else:
        state = stripe_client.retrieve_refund(refund_id=refund.provider_refund_id)
        if state is None:
            return False

    if state["status"] == "succeeded":
        _apply_refund_confirmation(
            db, payment, _confirmed_refund_total(payment) + _round2(float(refund.amount)), refund=refund,
        )
        try:
            _record_dashboard_refunds(db, payment)
        except Exception:
            db.rollback()
            logger.exception("listing_fee: dashboard refund catch-up failed (payment_id=%s)", payment.id)
        return True
    if state["status"] in ("failed", "canceled"):
        apply_refund_status_from_provider(
            db, refund.provider_refund_id, state["status"], failure_reason=state.get("failure_reason") or "",
        )
        return True
    return moved


def _record_dashboard_refunds(db: Session, payment: ListingFeePayment) -> None:
    """The webhook skips recording a dashboard refund while one of ours is
    still in flight; once ours has settled, catch up from Stripe's own total."""
    if not payment.provider_payment_intent_id:
        return
    refunded_minor = stripe_client.retrieve_amount_refunded(payment_intent_id=payment.provider_payment_intent_id)
    if refunded_minor is None:
        return
    _record_refund_issued_outside_the_app(
        db, payment, stripe_client.from_minor_units(refunded_minor, payment.currency),
        provider_event_id=f"reconcile:{payment.id}:{refunded_minor}",
    )


# A checkout this old is past its 31-minute Stripe session lifetime, so Stripe
# has a final answer for it.
PENDING_CHECKOUT_RECONCILE_AFTER = timedelta(minutes=45)


def reconcile_pending_checkouts(db: Session, *, now: datetime | None = None) -> int:
    """Hourly job (services/scheduled_jobs.py): a payment still PENDING after
    its Stripe session has ended means the webhook never arrived (and the host
    never came back to the page). Ask Stripe and settle it -- paid completes
    it (receipt, notification, auto-publish), expired marks it FAILED.
    Returns how many changed."""
    if not stripe_client.is_configured():
        return 0
    now = now or datetime.now(timezone.utc)
    pending = db.scalars(
        select(ListingFeePayment).where(
            ListingFeePayment.status == "PENDING",
            ListingFeePayment.provider_checkout_session_id.is_not(None),
            ListingFeePayment.created_at <= now - PENDING_CHECKOUT_RECONCILE_AFTER,
        )
    ).all()
    changed = 0
    for payment in pending:
        try:
            try:
                _reconcile_pending_checkout(db, payment, correlation_id="job:reconcile_pending_checkouts")
            except Exception as exc:
                if not stripe_client.is_missing_resource_error(exc):
                    raise
                # Made under another Stripe account/mode (e.g. test keys before
                # going live) -- it can never be paid here.
                _complete_payment_failure(
                    db, payment, CHECKOUT_EXPIRED_MESSAGE, correlation_id="job:reconcile_pending_checkouts", notify=False,
                )
            db.refresh(payment)
            if payment.status != "PENDING":
                changed += 1
        except Exception:
            db.rollback()
            logger.exception("listing_fee: pending checkout reconciliation failed (payment_id=%s)", payment.id)
    return changed
