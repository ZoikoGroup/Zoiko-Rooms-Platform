"""What we can do about reaching the provider of an interested room (ZR-EXT-OC-002 D02-02, SS4; ZR-EXT-DQ-001
RC-01, RC-02, SS6.2; ZR-EXT-GATE-003 C13, C14).

A room whose source gave no lawful contact is ``CONTACT_UNRESOLVED``. It is a valid end state, not a gap to fill:

* nothing is sent and no contact is guessed, scraped or bought;
* an owner record (name, mailing address) is not a landlord contact, rental authority or marketing permission;
* the room goes to approved internal sourcing / direct partner acquisition, or waits for the provider to register;
* the renter is told we are checking the room with the advertiser, and may widen the search.

This module only reads. ``resolve`` gives the state and the reason for one entry; ``sourcing_queue`` ranks the
unresolved rooms by how many customers asked about them; ``coverage`` reports contact completeness as four separate
numbers, never one inferred percentage (SS6.2).
"""

from __future__ import annotations

from typing import Any, Iterable

CONTACT_AVAILABLE, CONTACT_BLOCKED, CONTACT_UNRESOLVED = "CONTACT_AVAILABLE", "CONTACT_BLOCKED", "CONTACT_UNRESOLVED"

NO_SOURCE_CONTACT = "NO_SOURCE_CONTACT"
NO_OWNER_ON_RECORD = "NO_OWNER_ON_RECORD"
OWNER_ADDRESS_ONLY = "OWNER_ADDRESS_ONLY"
POLICY_BLOCKED = "POLICY_BLOCKED"

REASON_TEXT = {
    NO_SOURCE_CONTACT: "The source gave no advertiser contact for this room, and the owner has not been looked up.",
    NO_OWNER_ON_RECORD: "The source gave no advertiser contact, and RentCast has no owner on record for this address.",
    OWNER_ADDRESS_ONLY: ("The source gave no advertiser contact. The owner record is only a name and mailing address: "
                         "that is not a landlord contact, rental authority or marketing permission."),
    POLICY_BLOCKED: "There is an advertiser contact, but a source, market or contact rule blocks using it.",
}

NEXT_STEP = ("Nothing is sent and no contact is guessed. Route this room to approved partner sourcing, or wait for "
             "the provider to register. Do not invent an email or phone, buy contact data, or treat the owner's "
             "mailing address as a listing contact.")


def resolve(*, raw_contact: str, email_eligible: bool, eligibility_reasons: Iterable[str] = (),
            owner_checked: bool = False, owner_record: bool = False) -> dict[str, Any]:
    """The contact state of one room. ``email_eligible`` is the outcome of the existing invitation eligibility check
    (switches, source rights, market pack, suppression, subscriber class), so this never loosens any rule."""
    has_email = "@" in (raw_contact or "")
    if email_eligible:
        return {"state": CONTACT_AVAILABLE, "reason": None, "reason_text": None, "next_step": None,
                "owner_checked": owner_checked, "owner_record_only": False}
    if has_email:
        reasons = list(eligibility_reasons)
        return {"state": CONTACT_BLOCKED, "reason": POLICY_BLOCKED,
                "reason_text": REASON_TEXT[POLICY_BLOCKED] + (f" ({reasons[0]})" if reasons else ""),
                "next_step": "Resolve the blocking rule; nothing is sent while it applies.",
                "owner_checked": owner_checked, "owner_record_only": False}
    if owner_record:
        reason = OWNER_ADDRESS_ONLY
    elif owner_checked:
        reason = NO_OWNER_ON_RECORD
    else:
        reason = NO_SOURCE_CONTACT
    return {"state": CONTACT_UNRESOLVED, "reason": reason, "reason_text": REASON_TEXT[reason], "next_step": NEXT_STEP,
            "owner_checked": owner_checked, "owner_record_only": owner_record}


def sourcing_queue(entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Unresolved rooms for partner sourcing, most-asked-about first. Counts only: no customer or contact data.
    Each ``entry`` is the admin view of one interested customer (its ``contact`` and ``room`` parts are used)."""
    rooms: dict[str, dict[str, Any]] = {}
    for e in entries:
        contact = e.get("contact") or {}
        if contact.get("state") != CONTACT_UNRESOLVED:
            continue
        room = e.get("room") or {}
        key = str(e.get("room_key") or room.get("external_id") or e.get("key"))
        item = rooms.setdefault(key, {
            "room_key": key, "area": room.get("city"), "room_type": room.get("room_type"),
            "price_minor": room.get("advertised_price_minor"), "currency": room.get("currency"),
            "reason": contact.get("reason"), "owner_checked": bool(contact.get("owner_checked")),
            "interested": 0, "waiting_signup": 0, "first_asked_at": e.get("created_at"),
        })
        item["interested"] += 1
        item["waiting_signup"] += 1 if e.get("stage") == "WAITING_SIGNUP" else 0
        if e.get("created_at") and (item["first_asked_at"] is None or str(e["created_at"]) < str(item["first_asked_at"])):
            item["first_asked_at"] = e["created_at"]
    return sorted(rooms.values(), key=lambda r: (-r["interested"], str(r["first_asked_at"])))


def coverage(entries: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Contact completeness over distinct interested rooms, four levels reported separately (SS6.2). A level with no
    rooms is ``None``, never 0%."""
    seen: dict[str, dict[str, Any]] = {}
    for e in entries:
        room = e.get("room") or {}
        key = str(e.get("room_key") or room.get("external_id") or e.get("key"))
        seen.setdefault(key, e)
    total = len(seen)
    raw = sum(1 for e in seen.values() if (e.get("room") or {}).get("provider_contact"))
    reachable = sum(1 for e in seen.values() if "@" in str((e.get("room") or {}).get("provider_contact") or ""))
    usable = sum(1 for e in seen.values() if (e.get("contact") or {}).get("state") == CONTACT_AVAILABLE)
    unresolved = sum(1 for e in seen.values() if (e.get("contact") or {}).get("state") == CONTACT_UNRESOLVED)
    owner_only = sum(1 for e in seen.values() if (e.get("contact") or {}).get("owner_record_only"))

    def share(n: int) -> float | None:
        return None if total == 0 else n / total

    return {
        "distinct_rooms": total,
        "raw_source_contact": raw, "reachable_email_contact": reachable, "legally_usable_contact": usable,
        "unresolved": unresolved, "owner_record_only": owner_only,
        "share": {"raw_source_contact": share(raw), "reachable_email_contact": share(reachable),
                  "legally_usable_contact": share(usable), "unresolved": share(unresolved)},
    }
