"""The platform's recurring work, run hourly by the in-process scheduler in
app/main.py (and on demand by a super admin). Rent is paid to hosts
directly and recording it is optional, so nothing here can wait for a
payment to happen first -- each month's rent is created on its own
schedule, statuses move from UPCOMING to DUE to OVERDUE as dates pass, and
both sides get reminded.

Every job is idempotent: running it twice, or on two servers at once, never
creates a duplicate obligation or a second copy of the same reminder. One
job failing is logged and rolled back without stopping the others."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.crud import notification as notif_crud
from app.models.notification import Notification
from app.models.occupancy import Occupancy
from app.models.rental_payment import RentalPaymentObligation, RentalPaymentRecord

logger = logging.getLogger("uvicorn.error")

# Upper bound on months created for one occupancy in one run -- catches up a
# tenancy that fell behind without ever looping unbounded.
MAX_RENT_PERIODS_PER_RUN = 24


def _already_notified(db: Session, notification_type: str, entity_type: str, entity_id: int) -> bool:
    return db.scalar(
        select(Notification.id).where(
            Notification.notification_type == notification_type,
            Notification.related_entity_type == entity_type,
            Notification.related_entity_id == str(entity_id),
        ).limit(1)
    ) is not None


def expire_overdue_bookings(db: Session) -> int:
    """Offers past their confirmation window and signed bookings past their
    payment deadline (settings.direct_payment_confirmation_hold_days) --
    releases the room hold so it can be booked again."""
    from app.services.booking_expiry import sweep_expired_checkouts, sweep_expired_offers

    return len(sweep_expired_offers(db)) + len(sweep_expired_checkouts(db))


def _latest_rent_due_date(occupancy: Occupancy) -> date | None:
    """Same two places crud/occupancy.py:generate_next_rent_obligation looks:
    the first rent is linked to the agreement, later ones to the occupancy."""
    agreement = occupancy.offer.agreement if occupancy.offer else None
    obligations = list(occupancy.obligations) + (list(agreement.obligations) if agreement else [])
    due_dates = [o.due_date for o in obligations if o.obligation_type == "RENT"]
    return max(due_dates) if due_dates else None


def generate_due_rent(db: Session, *, today: date | None = None) -> int:
    """Creates each active tenancy's next rent period once the latest one's
    due date has arrived -- whether or not that one was recorded as paid.
    generate_next_rent_obligation itself refuses duplicates and stops at the
    lease end, so this only decides *when* to ask."""
    from app.crud.occupancy import generate_next_rent_obligation

    today = today or datetime.now(timezone.utc).date()
    created = 0
    occupancies = db.scalars(select(Occupancy).where(Occupancy.status == "ACTIVE")).all()
    for occupancy in occupancies:
        for _ in range(MAX_RENT_PERIODS_PER_RUN):
            latest = _latest_rent_due_date(occupancy)
            if latest is None or latest > today:
                break
            try:
                obligation = generate_next_rent_obligation(db, occupancy, admin=None)
            except HTTPException:
                break
            if obligation is None:
                break
            created += 1
            db.expire(occupancy)
    return created


def refresh_due_statuses(db: Session, *, today: date | None = None) -> int:
    """UPCOMING -> DUE -> OVERDUE only happens when something recomputes an
    obligation -- this recomputes every open one whose date has come, and
    tells both sides once when rent goes overdue."""
    from app.crud.rental_payment import recompute_obligation_status

    today = today or datetime.now(timezone.utc).date()
    candidates = db.scalars(
        select(RentalPaymentObligation).where(
            RentalPaymentObligation.status.in_(("UPCOMING", "DUE")),
            RentalPaymentObligation.due_date <= today,
        )
    ).all()
    changed = 0
    for obligation in candidates:
        before = obligation.status
        recompute_obligation_status(db, obligation)
        if obligation.status == before:
            continue
        changed += 1
        if obligation.status == "OVERDUE" and not _already_notified(
            db, "rental_payment.overdue", "rental_payment_obligation", obligation.id,
        ):
            label = obligation.display_label
            amount = f"{obligation.currency} {obligation.outstanding_amount:.2f}"
            notif_crud.notify_user_by_guest(
                db, obligation.tenant, title=f"{label.title()} overdue",
                message=(
                    f"Your {label} of {amount} was due on {obligation.due_date.isoformat()}. Pay your host directly "
                    "using the payment instructions, then record the payment."
                ),
                notification_type="rental_payment.overdue",
                related_entity_type="rental_payment_obligation", related_entity_id=str(obligation.id),
            )
            notif_crud.notify_user_by_party(
                db, obligation.recipient_party_id, title=f"{label.title()} overdue",
                message=(
                    f"A tenant's {label} of {amount} was due on {obligation.due_date.isoformat()} and hasn't been "
                    "recorded yet. If you've received it, mark it as received in Payments."
                ),
                notification_type="rental_payment.overdue",
                related_entity_type="rental_payment_obligation", related_entity_id=str(obligation.id),
            )
    db.commit()
    return changed


def send_due_soon_reminders(db: Session) -> int:
    from app.services.rental_payment_due_soon import sweep_rental_payment_due_soon

    return len(sweep_rental_payment_due_soon(db))


def send_signature_reminders(db: Session) -> int:
    """Emails each pending signer once when an agreement's signing deadline is
    within 24 hours (ZR-EML-AGR-002 reminder; deduplicated per deadline)."""
    from app.crud.leasing import send_signature_deadline_reminders

    return send_signature_deadline_reminders(db)


def link_payment_disputes_to_cases(db: Session) -> int:
    """Safety net: any open payment-record dispute without a dispute case
    (e.g. reported before the link existed, or its case failed to open)."""
    from app.services.payment_dispute_cases import link_open_payment_disputes

    return link_open_payment_disputes(db)


def expire_property_verifications(db: Session) -> int:
    """ZR-PROPERTY-VERIFY-001 Section 7: VERIFIED past expires_at -> EXPIRED."""
    from app.services.property_location_service import sweep_expired

    return sweep_expired(db)


def purge_property_location_evidence(db: Session) -> int:
    """Property evidence files past the pack's retention period are deleted."""
    from app.services.property_location_service import purge_expired_evidence

    return purge_expired_evidence(db)


def expire_authority_verifications(db: Session) -> int:
    """ZR-AUTHORITY-002 Section 9: expiring-soon notices and expiry, which
    applies the pack's listing control."""
    from app.services import authority_service

    result = authority_service.sweep_expiry(db)
    return result["expiring"] + result["expired"]


def recheck_authority_verifications(db: Session) -> int:
    """ZR-AUTHORITY-002: submitted authority cases waiting on property
    verification, OCR or the malware scanner are decided again
    automatically (there is no manual review queue)."""
    from app.services import authority_service

    changed = authority_service.recheck_pending(db)
    db.commit()
    return changed


def purge_authority_evidence(db: Session) -> int:
    from app.services import authority_service

    return authority_service.purge_expired_evidence(db)


def sweep_identity_reverification(db: Session) -> int:
    """ZR-IDENTITY-001 Section 7.3: verified identities whose policy
    renewal date has passed move to REVERIFICATION_REQUIRED."""
    from app.services.identity.service import sweep_reverification_due

    return sweep_reverification_due(db)


def purge_identity_evidence(db: Session) -> int:
    """ZR-IDENTITY-001 Section 9.2: delete raw identity evidence past the
    country pack's retention period (the decision itself is kept)."""
    from app.services.identity.service import purge_expired_evidence

    return purge_expired_evidence(db)






def reconcile_listing_fee_refunds(db: Session) -> int:
    """Listing Fee refunds stuck in PROCESSING are checked with Stripe (in case
    their webhook never arrived) -- succeeded ones confirmed, failed ones marked
    FAILED so they can be retried."""
    from app.crud.listing_fee import reconcile_processing_refunds

    return reconcile_processing_refunds(db)


def reconcile_listing_fee_checkouts(db: Session) -> int:
    """Listing Fee payments still PENDING after their Stripe session ended
    (webhook lost, host never came back) are settled from Stripe -- paid ones
    complete and their listing goes live, expired ones are marked FAILED."""
    from app.crud.listing_fee import reconcile_pending_checkouts

    return reconcile_pending_checkouts(db)


def publish_paid_listings(db: Session) -> int:
    """Listings that paid their Listing Fee but could not be published then go
    live once whatever blocked them is fixed."""
    from app.crud.listing_fee import publish_paid_listings as publish

    return publish(db)


def expire_listing_periods(db: Session) -> int:
    from app.crud.listing_fee import expire_listing_periods as expire

    return expire(db)


def alert_stuck_listing_payments(db: Session) -> int:
    from app.crud.listing_fee import alert_stuck_payments

    return alert_stuck_payments(db)


def refund_undelivered_listing_payments(db: Session) -> int:
    from app.crud.listing_fee import refund_undelivered_payments

    return refund_undelivered_payments(db)


def reconcile_listing_fee_ledger(db: Session) -> int:
    from app.crud.listing_fee_controls import run_daily_reconciliation

    return run_daily_reconciliation(db)


def process_external_outreach(db: Session) -> int:
    """ZR-AI-SEARCH-001 Section 9 step 3: email PENDING provider outreach
    (eligibility, market channel and suppression re-checked per row). Rows
    that cannot be emailed stay in the operator queue."""
    from app.services.outreach_worker import outreach_worker
    from app.services.provider_journey import email_dispatch

    return outreach_worker.process_pending_outreach(db, dispatch=email_dispatch)


def send_provider_agreements(db: Session) -> int:
    """ZR-SEARCH-003 SS9: send the provider agreement for e-signature once the
    provider has accepted our terms (market pack, contact and e-sign provider
    all re-checked; nothing is sent when any is missing)."""
    from app.services.provider_agreement_service import process_pending_agreements

    return process_pending_agreements(db)


def process_introduction_outbox(db: Session) -> int:
    """ZR-EXT-OC-002 SS11.1: settle introduction events still pending (a crash or a transient send failure). Every
    mutable gate is re-checked before each send; one that no longer holds cancels the release instead."""
    from app.services.introduction_outbox import process_outbox

    return sum(process_outbox(db).values())


def remind_hosts_to_reconfirm_availability(db: Session, *, now: datetime | None = None) -> int:
    """ZR-AI-SEARCH-001 Section 5.1 freshness: a published listing whose
    availability has not been confirmed within availability_freshness_days is
    ranked lower in search; remind its host (at most once per period)."""
    from app.models.listing import Listing

    now = now or datetime.now(timezone.utc)
    period = timedelta(days=settings.availability_freshness_days)
    stale = db.scalars(
        select(Listing).where(
            Listing.state == "PUBLISHED",
            Listing.party_id.is_not(None),
            (Listing.availability_confirmed_at.is_(None)) | (Listing.availability_confirmed_at <= now - period),
        )
    ).all()
    reminded = 0
    for listing in stale:
        recent = db.scalar(
            select(Notification.id).where(
                Notification.notification_type == "listing.availability_reconfirm",
                Notification.related_entity_id == str(listing.id),
                Notification.created_at >= now - period,
            ).limit(1)
        )
        if recent is not None:
            continue
        notif_crud.notify_user_by_party(
            db, listing.party_id, title="Is your room still available?",
            message=(
                f"Please confirm that \"{listing.name}\" is still available. Listings with a recent "
                "confirmation are shown higher in Zoiko Rooms search."
            ),
            notification_type="listing.availability_reconfirm",
            related_entity_type="listing", related_entity_id=str(listing.id),
        )
        reminded += 1
    if reminded:
        db.commit()
    return reminded


def sync_internalised_external_leads(db: Session) -> int:
    """ZR-AI-SEARCH-001 Section 9 step 8: claimed rooms whose listing passed
    the platform's gates and was published become internal inventory."""
    from app.services.provider_journey import sync_internalised

    return sync_internalised(db)


def expire_external_outreach(db: Session) -> int:
    """ZR-AI-SEARCH-001 Phase 1.3: expire SENT outreach with no response in TTL."""
    from app.services.outreach_worker import outreach_worker

    return outreach_worker.check_expired_outreach(db)


def sync_partner_feeds(db: Session) -> int:
    """ZR-AI-SEARCH-001 Tier A: pull every approved partner feed (UK BLM,
    US RESO, CSV/JSON) and apply it as the partner's current inventory."""
    from app.services.feed_sync import sync_partner_feeds as _sync

    return _sync(db)


def purge_stale_external_opportunities(db: Session) -> int:
    """ZR-AI-SEARCH-001 Section 12 retention: drop discovered external
    opportunities past their source TTL that were never acted on."""
    from app.services.outreach_worker import outreach_worker

    return outreach_worker.purge_stale_opportunities(db)


def purge_expired_source_records(db: Session) -> int:
    """ZR-EXT-API-001 SR-22: drop un-acted-on external candidates older than their
    source's retention_days. Anything tied to an outreach or case is kept as evidence."""
    from app.services.source_reconcile import purge_expired

    return purge_expired(db)


def expire_provider_certifications(db: Session) -> int:
    """ZR-EXT-GATE-003 SS15.1/15.3: a certification past its expiry, or whose source licence has expired,
    is suspended rather than left running."""
    from app.services import provider_certification

    from app.services import certification_runtime

    checks = certification_runtime.run_checks(db)  # schema drift, suppression SLO, cost anomaly
    return (provider_certification.expire_due(db) + provider_certification.sweep_licences(db)
            + checks["drifts"] + checks["slo_breaches"] + checks["cost_alerts"])


def remind_hosts_of_unconfirmed_payments(db: Session, *, now: datetime | None = None) -> int:
    """A renter recorded a direct payment and the host hasn't confirmed or
    questioned it after settings.payment_confirmation_reminder_days -- nudge
    the host once per record."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=settings.payment_confirmation_reminder_days)
    records = db.scalars(
        select(RentalPaymentRecord).where(
            RentalPaymentRecord.status == "PAYER_RECORDED",
            RentalPaymentRecord.created_at <= cutoff,
        )
    ).all()
    reminded = 0
    for record in records:
        if _already_notified(db, "rental_payment.confirmation_reminder", "rental_payment_record", record.id):
            continue
        obligation = record.obligation
        notif_crud.notify_user_by_party(
            db, obligation.recipient_party_id, title="Payment waiting for your confirmation",
            message=(
                f"A tenant recorded paying {record.declared_currency} {float(record.declared_amount):.2f} for "
                f"{obligation.display_label} on {record.declared_date.isoformat()}. Check you received it, then "
                "confirm it -- or report a problem -- in Payments."
            ),
            notification_type="rental_payment.confirmation_reminder",
            related_entity_type="rental_payment_record", related_entity_id=str(record.id),
        )
        reminded += 1
    if reminded:
        db.commit()
    return reminded


def apply_dispute_deadlines(db: Session) -> int:
    """Host<->renter dispute claims: unanswered ones accepted, unsettled ones
    referred to the outside body (crud/dispute_party_flow.py)."""
    from app.crud.dispute_party_flow import apply_dispute_deadlines as _apply

    return _apply(db)


def seed_help_centre(db: Session) -> int:
    """Puts the original Help centre articles into the knowledge base if
    they're missing (services/help_centre.py); a no-op once they're there."""
    from app.services.help_centre import seed_help_centre as seed

    return seed(db)


def close_inactive_support_tickets(db: Session) -> int:
    """Support tickets waiting on the user, or resolved, that have gone quiet
    are closed (services/support_assistant.py)."""
    from app.services.support_assistant import close_inactive_tickets

    return close_inactive_tickets(db)


def apply_deposit_deadlines(db: Session) -> int:
    """Deposit claims: unanswered items accepted, stalled disputes referred to
    the deposit scheme, and deposits whose claim window has closed settled
    (crud/deposit_party_flow.py)."""
    from app.crud.deposit_party_flow import apply_deposit_deadlines as run

    return run(db)


def activate_due_payment_instructions(db: Session) -> int:
    """Payment-detail changes whose cooling-off window has passed take
    effect (crud/rental_payment.py)."""
    from app.crud.rental_payment import activate_due_instructions

    return activate_due_instructions(db)


def redecide_legacy_property_reviews(db: Session) -> int:
    """Property checks still in the retired review queue, decided by the
    current rules (services/property_location_service.py)."""
    from app.services.property_location_service import redecide_legacy_reviews

    return redecide_legacy_reviews(db)


def apply_habitability_deadlines(db: Session) -> int:
    """Habitability issues: unanswered fixes confirmed, serious overdue ones
    credited (crud/habitability_incident.py)."""
    from app.crud.habitability_incident import apply_habitability_deadlines as _apply

    return _apply(db)


def apply_host_refund_deadlines(db: Session) -> int:
    """Refunds a host owes: deemed confirmed / overdue (crud/tenancy_settlement.py)."""
    from app.crud.tenancy_settlement import apply_host_refund_deadlines as _apply

    return _apply(db)


def notify_pending_move_outs(db: Session) -> int:
    """Hosts not yet told about a move-out waiting on them (crud/occupancy.py)."""
    from app.crud.occupancy import notify_pending_move_out_steps

    return notify_pending_move_out_steps(db)


def end_due_occupancies(db: Session) -> int:
    """Tenancies whose end date has arrived and whose room is handed back
    (crud/occupancy_lifecycle.py)."""
    from app.crud.occupancy_lifecycle import end_due_occupancies as _end

    return _end(db)


def apply_termination_response_deadlines(db: Session) -> int:
    """Termination proposals past their response deadline: accepted on
    silence for a ground, lapsed for a mutual surrender
    (crud/termination_responses.py)."""
    from app.crud.termination_responses import apply_due_responses

    return apply_due_responses(db)


def route_pending_termination_reviews(db: Session) -> int:
    """Cases stuck in the retired admin-review state go to the host and renter
    to settle between them (crud/termination_responses.py)."""
    from app.crud.termination_responses import route_pending_reviews_to_parties

    return route_pending_reviews_to_parties(db)


def remind_missing_deposit_scheme(db: Session) -> int:
    """A sublet whose UK deposit can't be paid until the protection scheme's details are added: the landlord
    and the original tenant are told once (services/sublet_payments.py)."""
    from app.services.sublet_payments import remind_missing_custodian_details

    return remind_missing_custodian_details(db)


def generate_shared_room_rent(db: Session) -> int:
    """Each active shared room's next month of rent share (co-tenant -> renter) is recorded as a payment
    (services/shared_room_payments.py)."""
    from app.services.shared_room_payments import sweep_shared_room_rent

    return sweep_shared_room_rent(db)


JOBS: tuple[tuple[str, Callable[[Session], int]], ...] = (
    ("expire_overdue_bookings", expire_overdue_bookings),
    ("generate_due_rent", generate_due_rent),
    ("refresh_due_statuses", refresh_due_statuses),
    ("send_due_soon_reminders", send_due_soon_reminders),
    ("send_signature_reminders", send_signature_reminders),
    ("link_payment_disputes_to_cases", link_payment_disputes_to_cases),
    ("sweep_identity_reverification", sweep_identity_reverification),
    ("purge_identity_evidence", purge_identity_evidence),
    ("expire_property_verifications", expire_property_verifications),
    ("purge_property_location_evidence", purge_property_location_evidence),
    ("expire_authority_verifications", expire_authority_verifications),
    ("recheck_authority_verifications", recheck_authority_verifications),
    ("purge_authority_evidence", purge_authority_evidence),
    ("remind_hosts_of_unconfirmed_payments", remind_hosts_of_unconfirmed_payments),
    ("reconcile_listing_fee_refunds", reconcile_listing_fee_refunds),
    ("reconcile_listing_fee_checkouts", reconcile_listing_fee_checkouts),
    # Publish first, so a listing that can go live is never refunded instead.
    ("publish_paid_listings", publish_paid_listings),
    ("alert_stuck_listing_payments", alert_stuck_listing_payments),
    ("refund_undelivered_listing_payments", refund_undelivered_listing_payments),
    ("expire_listing_periods", expire_listing_periods),
    ("reconcile_listing_fee_ledger", reconcile_listing_fee_ledger),
    ("process_external_outreach", process_external_outreach),
    ("send_provider_agreements", send_provider_agreements),
    ("process_introduction_outbox", process_introduction_outbox),
    ("expire_external_outreach", expire_external_outreach),
    ("sync_partner_feeds", sync_partner_feeds),
    ("sync_internalised_external_leads", sync_internalised_external_leads),
    ("remind_hosts_to_reconfirm_availability", remind_hosts_to_reconfirm_availability),
    ("purge_stale_external_opportunities", purge_stale_external_opportunities),
    ("purge_expired_source_records", purge_expired_source_records),
    ("expire_provider_certifications", expire_provider_certifications),
    ("route_pending_termination_reviews", route_pending_termination_reviews),
    ("apply_termination_response_deadlines", apply_termination_response_deadlines),
    ("notify_pending_move_outs", notify_pending_move_outs),
    ("end_due_occupancies", end_due_occupancies),
    ("apply_host_refund_deadlines", apply_host_refund_deadlines),
    ("apply_habitability_deadlines", apply_habitability_deadlines),
    ("redecide_legacy_property_reviews", redecide_legacy_property_reviews),
    ("activate_due_payment_instructions", activate_due_payment_instructions),
    ("apply_deposit_deadlines", apply_deposit_deadlines),
    ("generate_shared_room_rent", generate_shared_room_rent),
    ("remind_missing_deposit_scheme", remind_missing_deposit_scheme),
    ("close_inactive_support_tickets", close_inactive_support_tickets),
    ("seed_help_centre", seed_help_centre),
    ("apply_dispute_deadlines", apply_dispute_deadlines),
)


def run_scheduled_jobs(db: Session) -> dict[str, int | str]:
    """Runs every job in order; returns what each one did (a count, or
    "error" if it failed). A failure is rolled back and logged -- it never
    stops the jobs after it."""
    results: dict[str, int | str] = {}
    for name, job in JOBS:
        try:
            results[name] = job(db)
        except Exception:
            db.rollback()
            logger.exception("scheduled job %s failed", name)
            results[name] = "error"
    return results


_LISTING_FEE_JOB_NAMES = (
    "publish_paid_listings", "alert_stuck_listing_payments", "refund_undelivered_listing_payments",
    "expire_listing_periods",
)


def run_listing_fee_jobs_once() -> None:
    """The time-sensitive Listing Fee jobs, run far more often than the rest
    (settings.listing_fee_job_interval_seconds)."""
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        for name, job in JOBS:
            if name not in _LISTING_FEE_JOB_NAMES:
                continue
            try:
                job(db)
            except Exception:
                db.rollback()
                logger.exception("scheduled job %s failed", name)


# Any fixed number, the same on every server: pg_try_advisory_lock makes a
# run on one server skip while another server is mid-run.
_ADVISORY_LOCK_KEY = 7_425_310_001


def run_scheduled_jobs_once() -> dict[str, int | str] | None:
    """One scheduler tick with its own session. Returns None when another
    server already holds the run lock (Postgres only; other databases have
    no second server to race)."""
    from sqlalchemy import text

    from app.db.session import SessionLocal

    db = SessionLocal()
    engine = db.get_bind()
    # An advisory lock belongs to the connection that took it, so it's held on
    # its own connection for the whole run -- the jobs' session hands its
    # connection back to the pool on every commit, so taking the lock there
    # (and unlocking later on whatever connection it gets next) leaked it.
    lock_conn = engine.connect() if engine.dialect.name == "postgresql" else None
    locked = False
    try:
        if lock_conn is not None:
            locked = bool(lock_conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": _ADVISORY_LOCK_KEY}).scalar())
            lock_conn.commit()
            if not locked:
                return None
        return run_scheduled_jobs(db)
    finally:
        db.close()
        if lock_conn is not None:
            if locked:
                try:
                    lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _ADVISORY_LOCK_KEY})
                    lock_conn.commit()
                except Exception:
                    logger.exception("scheduled jobs: could not release the run lock")
            lock_conn.close()
