"""ZR-PAY-002 Section 2/12.1: the Listing Fee is the only money Zoiko Rooms
ever collects for itself -- a direct fee-collector/merchant relationship,
kept in its own tables with no foreign key into the rent/deposit/payout
domain in models/finance.py. Section 12.1's architecture rule ("do not build
a shared wallet/balance/settlement abstraction between platform_fee_payment
and rental_payment_record") is enforced structurally here: these tables
share nothing with Obligation/SimulatedPayment/PayoutRecord/LedgerEntry
beyond the generic, ownership-of-funds-free AuditEvent/DomainEvent/
Notification utilities every other domain in this codebase already uses.

Naming note: MarketPolicyPack.platform_fee_rate (models/market_policy.py) is
an unrelated concept -- the host-paid, percentage-of-rent commission on the
rent/payout domain. To avoid confusing the two, every object here is named
ListingFee*, never PlatformFee*, even though ZR-PAY-002 Section 12.1 itself
uses the platform_fee_* prefix."""

from datetime import date, datetime, timezone

from sqlalchemy import JSON, BigInteger, Date, DateTime, ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import settings
from app.db.base import Base

# ZR-PAY-CFG-001 Section 2.1 Price Book lifecycle. A price is created DRAFT
# and only becomes chargeable once an admin approves it (-> ACTIVE); the
# previous ACTIVE price for the same market/environment is RETIRED at that
# moment, so exactly one ACTIVE price can resolve.
LISTING_FEE_PRICE_STATUSES = ("DRAFT", "APPROVED", "ACTIVE", "RETIRED")
# INCLUSIVE: the amount already contains the tax (identified, not re-added).
# EXCLUSIVE: tax is added on top of the amount.
LISTING_FEE_TAX_BEHAVIORS = ("INCLUSIVE", "EXCLUSIVE")
# ZR-PAY-CFG-001 Decision 6: fixed by decision, not per price.
LISTING_FEE_QUOTE_TTL_SECONDS = 1800

LISTING_FEE_PAYMENT_STATUSES = ("PENDING", "SUCCEEDED", "FAILED")
LISTING_FEE_DISPUTE_STATUSES = ("OPEN", "WON", "LOST")
# ZR-PAY-002 Section 8.4's own state names, trimmed to what this build's
# single-refund-per-request flow actually produces -- REFUND_ELIGIBLE is a
# display-only derivation (a SUCCEEDED payment with remaining refundable
# amount), never a stored status.
LISTING_FEE_REFUND_STATUSES = ("REQUESTED", "PROCESSING", "PARTIALLY_REFUNDED", "REFUNDED", "FAILED")


class ListingFeePolicy(Base):
    """ZR-PAY-002 Section 8.1/10: the Listing Fee's own jurisdiction-resolved
    commercial configuration -- amount, currency, tax and disclosure, versioned
    and effective-dated the same way MarketPolicyPack is (crud/market_policy.py's
    resolve_market_policy). Deliberately its own table rather than new columns
    on MarketPolicyPack: the Listing Fee is a different money-flow domain
    (Zoiko's own merchant fee, not a rent/deposit/host-payout policy), and
    Section 12.1's architecture rule extends to not entangling their schemas.
    Listing-fee-quoting code must resolve values from here -- never hard-code
    an amount or branch on jurisdiction_code directly, same 'no hard-coded
    country branches' rule every other market-pack-shaped table in this
    codebase already follows."""

    __tablename__ = "listing_fee_policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    jurisdiction_code: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    version: Mapped[int] = mapped_column(nullable=False, default=1)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)

    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    tax_rate: Mapped[float] = mapped_column(Numeric(6, 4), default=0.0)
    # ZR-PAY-002 Section 1 refinement 4 / Section 8.1: "fee validity period" --
    # how long a resolved ListingFeeQuote may still be paid against before it
    # must be re-quoted. Also the structural fix for the "currency or country
    # changes between fee quote and checkout creation" negative test (Section
    # 16.1): checkout always reads amount/tax/currency off the frozen quote,
    # never re-resolves the policy, so nothing can drift between the two calls.
    quote_validity_minutes: Mapped[int] = mapped_column(default=30)
    legal_entity_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    tax_registration_number: Mapped[str] = mapped_column(String(50), default="")
    # ZR-PAY-002 Section 8.1: "mandatory pre-payment disclosures" shown on the
    # publish/checkout screen before [Pay Listing Fee] -- resolved text, never
    # hard-coded in frontend copy.
    disclosure_text: Mapped[str] = mapped_column(String(2000), default="")
    # ZR-PAY-002 Section 8.4: 'REFUND_ELIGIBLE -- Display only when
    # commercial policy/jurisdiction configuration permits.' False by
    # default -- same fail-closed-to-'nothing extra permitted' posture as
    # every other boolean gate in this codebase's own market-pack-shaped
    # tables (e.g. MarketPolicyPack.occupancy_eligibility_required). A
    # market/jurisdiction must explicitly opt a Listing Fee into being
    # refundable at all; refund_window_days further bounds *how long* after
    # payment it stays eligible once opted in -- null means no time limit.
    refund_eligible: Mapped[bool] = mapped_column(default=False)
    refund_window_days: Mapped[int | None] = mapped_column(nullable=True)
    # How long one payment keeps the listing public, counted from the moment
    # it is published. NULL = no expiry.
    duration_days: Mapped[int | None] = mapped_column(nullable=True)
    # Tax rate by billing country where it differs from tax_rate, e.g.
    # {"IE": 0.23}. Empty = one rate for everyone.
    country_tax_rates: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # -- ZR-PAY-CFG-001 Price Book fields --
    # Integer minor units (pence/cents) -- the source of truth for pricing.
    # `amount` above is kept as the decimal display value for older readers;
    # crud/listing_fee.py:price_amount_minor derives minor units from it for
    # any row created before this column existed.
    amount_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")
    tax_behavior: Mapped[str] = mapped_column(String(20), default="EXCLUSIVE")
    # Finance/Tax-approved tax rule/classification this price's tax_rate
    # comes from. Required before a price can be approved -- an unknown tax
    # treatment fails closed (Decision 2).
    tax_rule_reference: Mapped[str] = mapped_column(String(200), default="")
    billing_entity_id: Mapped[int | None] = mapped_column(ForeignKey("billing_entities.id"), nullable=True)
    # Environment isolation (PAY-CFG-12): a price only resolves in the
    # environment it was created in, so test/staging prices can never
    # become chargeable in production.
    environment: Mapped[str] = mapped_column(String(20), default=lambda: settings.environment.strip().lower())
    created_by_admin_id: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"), nullable=True)
    approved_by_admin_id: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    billing_entity: Mapped["BillingEntity | None"] = relationship()


class ListingFeeQuote(Base):
    """ZR-PAY-002 Section 8.1/12.2 POST /listing-fees/quotes: an immutable,
    time-boxed price snapshot a checkout is created from. `policy_snapshot`
    freezes the resolving ListingFeePolicy's id/version/legal-entity/tax
    fields at quote time -- the same 'reproducible from the snapshot, not
    from whatever policy happens to be current' discipline
    crud/market_policy.py:to_policy_snapshot already applies to deposit/
    sublet/termination decisions."""

    __tablename__ = "listing_fee_quotes"

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[str] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"), nullable=False, index=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="CASCADE"), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    total_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    # ZR-PAY-CFG-001 10.1 quote contract, in integer minor units.
    amount_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tax_amount_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_amount_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    policy_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    promotion_id: Mapped[int | None] = mapped_column(nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    listing: Mapped["Listing"] = relationship()
    party: Mapped["Party"] = relationship()
    payments: Mapped[list["ListingFeePayment"]] = relationship(back_populates="quote")


    # ZR-PAY-CFG-001 10.1 contract fields, read from the frozen snapshot.
    @property
    def fee_amount_minor(self) -> int | None:
        return self.amount_minor

    @property
    def market(self) -> str | None:
        return (self.policy_snapshot or {}).get("market") or (self.policy_snapshot or {}).get("jurisdiction")

    @property
    def tax_behavior(self) -> str | None:
        return (self.policy_snapshot or {}).get("tax_behavior")

    @property
    def tax_rate(self) -> float | None:
        return (self.policy_snapshot or {}).get("tax_rate")

    @property
    def price_book_version(self) -> int | None:
        snapshot = self.policy_snapshot or {}
        return snapshot.get("price_book_version", snapshot.get("policy_version"))

    @property
    def billing_entity_id(self) -> str | None:
        entity = (self.policy_snapshot or {}).get("billing_entity")
        return entity.get("code") if entity else None

    @property
    def billing_entity_name(self) -> str | None:
        return (self.policy_snapshot or {}).get("legal_entity_name")

    @property
    def disclosure_text(self) -> str | None:
        return (self.policy_snapshot or {}).get("disclosure_text")

    @property
    def promo_code(self) -> str | None:
        return (self.policy_snapshot or {}).get("promo_code")

    @property
    def discount_minor(self) -> int:
        return (self.policy_snapshot or {}).get("discount_minor") or 0

    @property
    def duration_days(self) -> int | None:
        return (self.policy_snapshot or {}).get("duration_days")

    @property
    def refund_eligible(self) -> bool:
        return bool((self.policy_snapshot or {}).get("refund_eligible"))

    @property
    def refund_window_days(self) -> int | None:
        return (self.policy_snapshot or {}).get("refund_window_days")

    @property
    def auto_refund_after_hours(self) -> int | None:
        return (self.policy_snapshot or {}).get("auto_refund_after_hours")


class ListingFeePayment(Base):
    """ZR-PAY-002 Section 8.2/12.2 POST /listing-fees/checkout-sessions: one
    Listing Fee checkout attempt. `idempotency_key` is DB-unique, same
    retried-request guard as models/finance.py:SimulatedPayment.
    `provider_payment_intent_id` is a real Stripe PaymentIntent id when
    configured (created straight into Zoiko's own Stripe balance -- no
    Connect destination), otherwise a generated placeholder, same
    disclosed-simulation posture as the rent domain's own dispatch path.
    Amount/currency are copied from the quote at creation time and never
    re-resolved, so a later policy change can't retroactively alter an
    in-flight checkout."""

    __tablename__ = "listing_fee_payments"
    # Unique indexes (not constraints), matching migration 8f1a2c3d4e5b.
    __table_args__ = (
        Index("uq_listing_fee_payments_idempotency_key", "idempotency_key", unique=True),
        Index("uq_listing_fee_payments_provider_intent", "provider_payment_intent_id", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("listing_fee_quotes.id", ondelete="CASCADE"), nullable=False, index=True)
    listing_id: Mapped[str] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"), nullable=False, index=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id", ondelete="CASCADE"), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    billing_country: Mapped[str] = mapped_column(String(2), default="")
    # The paid listing period: starts when the listing is first published.
    service_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Refunded in full if the listing is still unpublished by then.
    recovery_deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Known immediately at checkout creation (Stripe returns the Checkout
    # Session id synchronously) -- this is what the return-leg from Stripe's
    # hosted page resolves against (see crud/listing_fee.py:
    # get_payment_by_checkout_session_id), and what the webhook's
    # checkout.session.* handling looks this row up by.
    provider_checkout_session_id: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    # NOT known until the customer actually completes Stripe's hosted page --
    # Stripe only creates the underlying PaymentIntent at that point, not at
    # Checkout Session creation time (unlike a raw PaymentIntent, which is
    # confirmed to exist immediately). Backfilled by the webhook's
    # checkout.session.completed handling once it does.
    provider_payment_intent_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    failure_message: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A bank chargeback against a SUCCEEDED payment (charge.dispute.*).
    # OPEN/LOST mean the fee is no longer held, so it stops satisfying the
    # publication gate; WON restores it. Null = never disputed.
    dispute_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    provider_dispute_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    disputed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    quote: Mapped["ListingFeeQuote"] = relationship(back_populates="payments")
    listing: Mapped["Listing"] = relationship()
    party: Mapped["Party"] = relationship()
    receipt: Mapped["ListingFeeReceipt"] = relationship(back_populates="payment", uselist=False)
    refunds: Mapped[list["ListingFeeRefund"]] = relationship(back_populates="payment")


class ListingFeeReceipt(Base):
    """ZR-PAY-002 Section 8.5: the immutable receipt/invoice for one
    SUCCEEDED ListingFeePayment. Rendered and hashed exactly once -- same
    render-once-then-persist discipline as models/finance.py:PaymentReceipt.
    legal_entity_name/tax fields are frozen copies of the quote's own
    policy_snapshot, never re-read from a possibly-since-changed
    ListingFeePolicy row."""

    __tablename__ = "listing_fee_receipts"
    __table_args__ = (
        Index("uq_listing_fee_receipts_payment_id", "payment_id", unique=True),
        Index("uq_listing_fee_receipts_receipt_number", "receipt_number", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("listing_fee_payments.id", ondelete="CASCADE"), nullable=False)
    receipt_number: Mapped[str] = mapped_column(String(30), nullable=False)
    legal_entity_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    tax_registration_number: Mapped[str] = mapped_column(String(50), default="")
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    tax_rate: Mapped[float] = mapped_column(Numeric(6, 4), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    total_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    payment: Mapped["ListingFeePayment"] = relationship(back_populates="receipt")


class ListingFeeRefund(Base):
    """ZR-PAY-002 Section 8.4/11: 'Issue Listing Fee refund' is a restricted
    admin action, gated at the route level (super_admin -- see
    api/routes/listing_fees.py). Single-attempt shape (no separate
    request/decide split like models/finance.py:RefundRequest): the Listing
    Fee is Zoiko's own direct charge, so a restricted admin's request IS the
    decision -- there is no separate 'business judgment about distributing
    someone else's custodied money' step the rent-refund domain has.
    `idempotency_key` is DB-unique, same retried-request guard as every
    other financial command in this codebase."""

    __tablename__ = "listing_fee_refunds"
    __table_args__ = (
        Index("uq_listing_fee_refunds_idempotency_key", "idempotency_key", unique=True),
        Index("uq_listing_fee_refunds_provider_refund_id", "provider_refund_id", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("listing_fee_payments.id", ondelete="CASCADE"), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    reason: Mapped[str] = mapped_column(String(2000), default="")
    status: Mapped[str] = mapped_column(String(20), default="REQUESTED")
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_refund_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    requested_by_admin_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"), nullable=False)
    failure_message: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The credit note issued once the refund is confirmed -- the tax document
    # that reverses (part of) the fee's receipt. Numbered from its own
    # gap-free series (crud/document_sequence.py). Null until issued.
    credit_note_number: Mapped[str | None] = mapped_column(String(30), unique=True, nullable=True)
    credit_note_storage_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    credit_note_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    credit_note_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    payment: Mapped["ListingFeePayment"] = relationship(back_populates="refunds")


class ListingFeeProviderEvent(Base):
    """Idempotent webhook event ledger for the Listing Fee's own Stripe
    events -- same provider_event_id-unique dedup idiom as
    models/finance.py:PaymentProviderEvent, kept as its own table rather than
    reused so a replayed rent-domain event id can never collide with (or be
    mistaken for) a Listing Fee one."""

    __tablename__ = "listing_fee_provider_events"
    __table_args__ = (Index("uq_listing_fee_provider_events_event_id", "provider_event_id", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    provider_event_id: Mapped[str] = mapped_column(String(100), nullable=False)
    listing_fee_payment_id: Mapped[int | None] = mapped_column(ForeignKey("listing_fee_payments.id"), nullable=True)
    listing_fee_refund_id: Mapped[int | None] = mapped_column(ForeignKey("listing_fee_refunds.id"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ListingFeeWaiver(Base):
    """A super admin's recorded decision that a listing owes no Listing Fee --
    never represented as a payment."""

    __tablename__ = "listing_fee_waivers"

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[str] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    duration_days: Mapped[int | None] = mapped_column(nullable=True)
    granted_by_admin_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    service_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ListingFeePromotion(Base):
    """A discount code for one market. One code per checkout (no stacking) and
    one use per listing. A free listing is a waiver, not a 100% code."""

    __tablename__ = "listing_fee_promotions"
    __table_args__ = (Index("uq_listing_fee_promotions_code", "code", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    jurisdiction_code: Mapped[str] = mapped_column(String(10), nullable=False)
    percent_off: Mapped[int | None] = mapped_column(nullable=True)
    amount_off_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    max_redemptions: Mapped[int | None] = mapped_column(nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_by_admin_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ListingFeeRefundRequest(Base):
    """A host asking for their fee back. It moves no money until a super admin
    approves it, which creates the ordinary ListingFeeRefund."""

    __tablename__ = "listing_fee_refund_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("listing_fee_payments.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="OPEN")
    decision_note: Mapped[str] = mapped_column(String(500), default="")
    decided_by_admin_id: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
