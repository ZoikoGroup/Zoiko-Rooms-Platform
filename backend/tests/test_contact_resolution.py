"""ZR-EXT-OC-002 D02-02 / ZR-EXT-DQ-001 RC-01, RC-02 / ZR-EXT-GATE-003 C13, C14: a room with no lawful provider contact is
CONTACT_UNRESOLVED -- shown with a reason and a next step, ranked for sourcing, and counted in a contact-coverage report."""

from __future__ import annotations

from app.services import contact_resolution as cr

from tests.test_external_interests_admin import BASE, _ck, _pending, _setup, _signed_up  # noqa: F401
import pytest

pytestmark = pytest.mark.usefixtures("external_activated")


def test_a_room_with_no_source_contact_is_unresolved_and_says_why():
    r = cr.resolve(raw_contact="", email_eligible=False, owner_checked=False)
    assert r["state"] == cr.CONTACT_UNRESOLVED and r["reason"] == cr.NO_SOURCE_CONTACT
    assert "invent" in r["next_step"] and "partner sourcing" in r["next_step"]


def test_no_owner_on_record_is_a_final_unresolved_state():
    r = cr.resolve(raw_contact="", email_eligible=False, owner_checked=True, owner_record=False)
    assert r["reason"] == cr.NO_OWNER_ON_RECORD and r["state"] == cr.CONTACT_UNRESOLVED


def test_an_owner_address_alone_is_not_a_contact():  # RC-02, T11, Q06
    r = cr.resolve(raw_contact="", email_eligible=False, owner_checked=True, owner_record=True)
    assert r["state"] == cr.CONTACT_UNRESOLVED and r["reason"] == cr.OWNER_ADDRESS_ONLY and r["owner_record_only"] is True
    assert "not a landlord contact" in r["reason_text"]


def test_a_contact_the_rules_block_is_blocked_not_unresolved():
    r = cr.resolve(raw_contact="agent@agency.test", email_eligible=False, eligibility_reasons=["Provider outreach is switched off"])
    assert r["state"] == cr.CONTACT_BLOCKED and "switched off" in r["reason_text"]


def test_an_eligible_contact_is_available():
    assert cr.resolve(raw_contact="agent@agency.test", email_eligible=True)["state"] == cr.CONTACT_AVAILABLE


def _entry(key, state, stage="SIGNED_UP", when="2026-12-01T00:00:00", contact="", owner_only=False):
    return {"key": f"opp-{key}", "room_key": key, "stage": stage, "created_at": when,
            "room": {"city": "Palmer, MA", "room_type": "Apartment", "provider_contact": contact},
            "contact": {"state": state, "reason": cr.NO_SOURCE_CONTACT, "owner_checked": False, "owner_record_only": owner_only}}


def test_the_sourcing_queue_ranks_rooms_by_interest_and_carries_no_personal_data():
    entries = [_entry("A", cr.CONTACT_UNRESOLVED), _entry("B", cr.CONTACT_UNRESOLVED), _entry("B", cr.CONTACT_UNRESOLVED, "WAITING_SIGNUP"),
               _entry("C", cr.CONTACT_AVAILABLE, contact="a@b.test")]
    queue = cr.sourcing_queue(entries)
    assert [q["room_key"] for q in queue] == ["B", "A"]
    assert queue[0]["interested"] == 2 and queue[0]["waiting_signup"] == 1
    assert not {"email", "phone", "customer", "provider_contact"} & set(queue[0])


def test_coverage_reports_four_levels_separately_and_none_when_empty():
    assert cr.coverage([])["share"]["legally_usable_contact"] is None
    entries = [_entry("A", cr.CONTACT_UNRESOLVED), _entry("A", cr.CONTACT_UNRESOLVED), _entry("B", cr.CONTACT_UNRESOLVED, owner_only=True),
               _entry("C", cr.CONTACT_AVAILABLE, contact="a@b.test"), _entry("D", cr.CONTACT_BLOCKED, contact="x@y.test")]
    c = cr.coverage(entries)
    assert c["distinct_rooms"] == 4  # a room many customers asked about counts once
    assert (c["raw_source_contact"], c["reachable_email_contact"], c["legally_usable_contact"]) == (2, 2, 1)
    assert c["unresolved"] == 2 and c["owner_record_only"] == 1
    assert c["share"]["legally_usable_contact"] == 0.25


def test_the_admin_list_marks_an_address_only_room_unresolved_and_queues_it(client, db_session):  # C13
    _signed_up(db_session, "a@example.test", "Ann Asker", i=1)
    _signed_up(db_session, "b@example.test", "Bob Booker", i=1)
    _pending(db_session, "lead@example.test", i=1)
    body = client.get(BASE, cookies=_ck(db_session)).json()
    assert {i["contact"]["state"] for i in body["interests"]} == {cr.CONTACT_UNRESOLVED}
    queue = body["sourcing"]["queue"]
    assert len(queue) == 1 and queue[0]["interested"] == 3 and queue[0]["waiting_signup"] == 1
    assert body["sourcing"]["coverage"]["distinct_rooms"] == 1
    assert body["sourcing"]["coverage"]["share"]["legally_usable_contact"] == 0.0
