"""An audit event for a room with a long id must be stored, not crash the request (audit_events.resource_id is
VARCHAR(50)). A crash after the invitation email was sent made the admin send it twice."""
from sqlalchemy import select

from app.models.audit import AuditEvent
from app.services.audit_ext import audit_resource_id, log_external_search_event


def test_a_short_id_is_stored_as_it_is():
    assert audit_resource_id("rentcast:abc123") == "rentcast:abc123"
    assert audit_resource_id("x" * 50) == "x" * 50


def test_a_long_id_is_shortened_to_fit_and_stays_distinct():
    a = "rentcast:room:497308c17f9d79aa1e1cc9644845d461a07485bb"
    b = "rentcast:room:497308c17f9d79aa1e1cc9644845d461a07485bc"  # differs in the last character only
    assert len(a) > 50
    assert len(audit_resource_id(a)) <= 50 and len(audit_resource_id(b)) <= 50
    assert audit_resource_id(a) != audit_resource_id(b)
    assert audit_resource_id(a) == audit_resource_id(a)  # the same room always gives the same value
    assert audit_resource_id(a).startswith("rentcast:room:")  # still readable


def test_logging_an_event_for_a_long_room_id_stores_a_value_that_fits(db_session):
    long_id = "rentcast:3821-Hargis-Street-Apartment-Unit-12B,-Austin,-TX-78723"
    log_external_search_event(
        db_session, action="listing_invite.sent", resource_type="external_listing", resource_id=long_id,
        reason="admin:1;invitation:5", after_state="SENT",
    )
    db_session.flush()
    row = db_session.scalar(select(AuditEvent).where(AuditEvent.action == "listing_invite.sent"))
    assert row is not None and len(row.resource_id) <= 50
