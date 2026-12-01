"""Mobile app phase 2: saved rooms, push devices and sending, quiet hours in a time
zone, application ids on notifications, and self-service account deletion."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.crud import notification as notif_crud
from app.models.identity_verification import IdentityVerification
from app.models.notification import Notification
from app.models.push_device import PushDevice
from app.models.saved_listing import SavedListing
from app.models.user_account import UserAccount
from app.services import push
from tests.conftest import _make_user, auth_user_cookie
from tests.test_self_listing_restriction import _make_host_and_listing

TOKEN = "ExponentPushToken[abcdefghij1234567890]"


class TestSavedListings:
    def test_save_list_and_remove_a_published_room(self, client, db_session: Session):
        _host, listing_id = _make_host_and_listing(db_session, email="host-saved@test.com")
        user = _make_user(db_session, email="saver@test.com")
        c = auth_user_cookie(user)

        assert client.put(f"/api/users/saved-listings/{listing_id}", cookies=c).status_code == 204
        assert client.put(f"/api/users/saved-listings/{listing_id}", cookies=c).status_code == 204  # idempotent
        r = client.get("/api/users/saved-listings", cookies=c)
        assert r.status_code == 200, r.text
        [row] = r.json()
        assert row["listingId"] == listing_id and row["available"] is True and row["listing"]["id"] == listing_id
        assert client.get("/api/users/saved-listings/ids", cookies=c).json() == [listing_id]

        other = auth_user_cookie(_make_user(db_session, email="other-saver@test.com"))
        assert client.get("/api/users/saved-listings", cookies=other).json() == []

        assert client.delete(f"/api/users/saved-listings/{listing_id}", cookies=c).status_code == 204
        assert client.get("/api/users/saved-listings", cookies=c).json() == []

    def test_unknown_or_unpublished_room_cannot_be_saved(self, client, db_session: Session):
        user = _make_user(db_session, email="saver2@test.com")
        assert client.put("/api/users/saved-listings/L-NOPE", cookies=auth_user_cookie(user)).status_code == 404

    def test_a_room_that_stops_being_public_stays_listed_as_unavailable(self, client, db_session: Session):
        from app.models.listing import Listing

        _host, listing_id = _make_host_and_listing(db_session, email="host-saved3@test.com")
        user = _make_user(db_session, email="saver3@test.com")
        c = auth_user_cookie(user)
        client.put(f"/api/users/saved-listings/{listing_id}", cookies=c)
        db_session.get(Listing, listing_id).state = "PAUSED"
        db_session.commit()
        [row] = client.get("/api/users/saved-listings", cookies=c).json()
        assert row["available"] is False and row["listing"] is None

    def test_signed_out_is_refused(self, client):
        assert client.get("/api/users/saved-listings").status_code == 401


class TestPushDevices:
    def test_register_validates_the_token_and_moves_it_between_accounts(self, client, db_session: Session):
        a = _make_user(db_session, email="phone-a@test.com")
        b = _make_user(db_session, email="phone-b@test.com")
        assert client.post("/api/users/push-devices", json={"token": "not-a-token"}, cookies=auth_user_cookie(a)).status_code == 422
        assert client.post("/api/users/push-devices", json={"token": TOKEN, "platform": "ios"}, cookies=auth_user_cookie(a)).status_code == 204
        assert db_session.query(PushDevice).one().user_id == a.id

        # Same phone, now signed in as b: the token follows the latest account.
        assert client.post("/api/users/push-devices", json={"token": TOKEN}, cookies=auth_user_cookie(b)).status_code == 204
        db_session.expire_all()
        assert db_session.query(PushDevice).one().user_id == b.id

        # a cannot unregister b's phone; b can.
        client.post("/api/users/push-devices/unregister", json={"token": TOKEN}, cookies=auth_user_cookie(a))
        assert db_session.query(PushDevice).count() == 1
        client.post("/api/users/push-devices/unregister", json={"token": TOKEN}, cookies=auth_user_cookie(b))
        assert db_session.query(PushDevice).count() == 0


class _NoClose:
    """Lets dispatch() use the test session without closing it."""

    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        return getattr(self._db, name)

    def close(self):
        pass


class TestPushSending:
    def _pending(self, user_id: int, category: str = "LEASING", entity=("application", "7")):
        return [{
            "user_id": user_id, "category": category, "title": "New offer", "body": "You have a new offer",
            "data": {"notificationId": 1, "notificationType": "offer.sent", "relatedEntityType": entity[0], "relatedEntityId": entity[1]},
        }]

    def test_quiet_hours_use_the_users_time_zone_and_safety_always_sends(self, db_session: Session):
        user = _make_user(db_session, email="quiet@test.com")
        db_session.add(PushDevice(user_id=user.id, token=TOKEN))
        pref = notif_crud.get_or_create_preference_for_user(db_session, user.id)
        notif_crud.update_preference(db_session, pref, opted_out_categories=[], quiet_hours_enabled=True,
                                     quiet_hours_start_minute=22 * 60, quiet_hours_end_minute=7 * 60,
                                     time_zone="Asia/Kolkata", set_time_zone=True)
        late_in_india = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)  # 23:30 in Kolkata
        midday_in_india = datetime(2026, 12, 1, 6, 30, tzinfo=timezone.utc)  # 12:00 in Kolkata
        assert push.build_messages(db_session, self._pending(user.id), late_in_india) == []
        assert len(push.build_messages(db_session, self._pending(user.id), midday_in_india)) == 1
        assert len(push.build_messages(db_session, self._pending(user.id, "DISPUTES_AND_SAFETY"), late_in_india)) == 1

    def test_message_carries_the_application_id_and_a_dead_token_is_disabled(self, db_session: Session, monkeypatch):
        user = _make_user(db_session, email="dead@test.com")
        db_session.add(PushDevice(user_id=user.id, token=TOKEN))
        db_session.commit()
        sent: list = []

        def fake_post(messages):
            sent.extend(messages)
            return [{"status": "error", "details": {"error": "DeviceNotRegistered"}}]

        monkeypatch.setattr(push, "_post", fake_post)
        assert push.dispatch(self._pending(user.id), session_factory=lambda: _NoClose(db_session)) == 1
        assert sent[0]["to"] == TOKEN and sent[0]["data"]["applicationId"] == 7
        db_session.expire_all()
        assert db_session.query(PushDevice).one().disabled_at is not None

    def test_alerts_are_queued_only_when_push_is_on_and_dropped_on_rollback(self, db_session: Session, monkeypatch):
        user = _make_user(db_session, email="queue@test.com")
        db_session.commit()
        monkeypatch.setattr(settings, "push_provider", "off")
        notif_crud.notify_user(db_session, user.id, title="t", message="m", notification_type="application.received")
        assert "zr_pending_push" not in db_session.info

        monkeypatch.setattr(settings, "push_provider", "expo")
        notif_crud.notify_user(db_session, user.id, title="t2", message="m2", notification_type="application.decided",
                               related_entity_type="application", related_entity_id="9")
        assert len(db_session.info["zr_pending_push"]) == 1
        db_session.rollback()
        assert "zr_pending_push" not in db_session.info


class TestNotificationLinksAndPreferences:
    def test_list_includes_the_application_id_for_application_notices(self, client, db_session: Session):
        user = _make_user(db_session, email="links@test.com")
        notif_crud.notify_user(db_session, user.id, title="t", message="m", notification_type="application.decided",
                               related_entity_type="application", related_entity_id="42:3")
        notif_crud.notify_user(db_session, user.id, title="t", message="m", notification_type="listing.published",
                               related_entity_type="listing", related_entity_id="L-1")
        db_session.commit()
        rows = {n["relatedEntityType"]: n for n in client.get("/api/users/notifications", cookies=auth_user_cookie(user)).json()}
        assert rows["application"]["applicationId"] == 42
        assert rows["listing"]["applicationId"] is None

    def test_time_zone_is_saved_validated_and_kept_when_not_sent(self, client, db_session: Session):
        user = _make_user(db_session, email="tz@test.com")
        c = auth_user_cookie(user)
        body = {"optedOutCategories": [], "quietHoursEnabled": True, "quietHoursStartMinute": 1320, "quietHoursEndMinute": 420}
        assert client.put("/api/users/notifications/preferences", json={**body, "timeZone": "Mars/Base"}, cookies=c).status_code == 422
        r = client.put("/api/users/notifications/preferences", json={**body, "timeZone": "Asia/Kolkata"}, cookies=c)
        assert r.status_code == 200 and r.json()["timeZone"] == "Asia/Kolkata"
        # The website does not send a time zone: saving from it must not wipe the app's.
        r = client.put("/api/users/notifications/preferences", json=body, cookies=c)
        assert r.json()["timeZone"] == "Asia/Kolkata"


class TestAccountDeletion:
    def test_wrong_password_and_open_work_block_deletion(self, client, db_session: Session):
        host, _listing = _make_host_and_listing(db_session, email="busy-host@test.com")
        c = auth_user_cookie(host)
        assert client.post("/api/users/account/delete", json={"password": "nope"}, cookies=c).status_code == 400
        r = client.post("/api/users/account/delete", json={"password": "password123"}, cookies=c)
        assert r.status_code == 409  # a live listing must be closed first
        assert db_session.get(UserAccount, host.id).deleted_at is None

    def test_deletion_erases_personal_data_and_keeps_the_account_unusable(self, client, db_session: Session):
        from app.models.party import Party

        party = Party(party_type="renter", status="active", jurisdiction="IN")
        db_session.add(party)
        db_session.flush()
        user = _make_user(db_session, email="leaver@test.com")
        user.party_id = party.id
        user.phone = "+44 7700 900123"
        db_session.add(IdentityVerification(party_id=party.id, document_type="passport", document_category="identity",
                                            status="verified", legal_name_snapshot="Lee Ver"))
        db_session.add(PushDevice(user_id=user.id, token=TOKEN))
        _h, listing_id = _make_host_and_listing(db_session, email="host-of-saved@test.com")
        db_session.add(SavedListing(user_id=user.id, listing_id=listing_id))
        notif_crud.notify_user(db_session, user.id, title="t", message="m", notification_type="application.decided")
        db_session.commit()
        user_id = user.id

        r = client.post("/api/users/account/delete", json={"password": "password123", "reason": "done"}, cookies=auth_user_cookie(user))
        assert r.status_code == 200, r.text
        assert r.json()["ok"] is True and r.json()["retained"]

        db_session.expire_all()
        gone = db_session.get(UserAccount, user_id)
        assert gone.deleted_at is not None and gone.is_active is False
        assert gone.email != "leaver@test.com" and gone.email.endswith("@deleted.invalid")
        assert gone.full_name == "Deleted user" and gone.phone == ""
        assert db_session.query(PushDevice).filter_by(user_id=user_id).count() == 0
        assert db_session.query(SavedListing).filter_by(user_id=user_id).count() == 0
        assert db_session.query(Notification).filter_by(recipient_user_id=user_id).count() == 0
        iv = db_session.query(IdentityVerification).filter_by(party_id=party.id).one()
        assert iv.legal_name_snapshot == "" and iv.evidence_purged_at is not None

        # Cannot sign in; the old email is free to register again.
        assert client.post("/api/users/login", json={"email": "leaver@test.com", "password": "password123"}).status_code in (400, 401)
        assert client.get("/api/users/me", cookies=auth_user_cookie(gone)).status_code == 401


class TestMessageBlocking:
    def test_host_blocks_a_renter_then_unblocks(self, client, db_session: Session):
        from tests.test_host_offer_agreement_decisions import _submit_and_approve_application
        from tests.test_self_listing_restriction import _make_verified_renter

        host, listing_id = _make_host_and_listing(db_session, email="block-host@test.com")
        renter = _make_verified_renter(db_session, email="block-renter@test.com")
        app_id = _submit_and_approve_application(client, host, renter, listing_id)
        rc, hc = auth_user_cookie(renter), auth_user_cookie(host)
        rmsg = f"/api/users/rentals/applications/{app_id}/messages"
        hmsg = f"/api/users/hosting/applications/{app_id}/messages"

        assert client.post(rmsg, json={"body": "hello"}, cookies=rc).status_code == 201
        r = client.put(f"/api/users/hosting/applications/{app_id}/block", cookies=hc)
        assert r.status_code == 200 and r.json() == {"blockedByMe": True, "blockedByThem": False}
        assert client.get(f"/api/users/rentals/applications/{app_id}/block", cookies=rc).json() == {"blockedByMe": False, "blockedByThem": True}

        blocked = client.post(rmsg, json={"body": "are you there?"}, cookies=rc)
        assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "BLOCKED"
        assert client.post(hmsg, json={"body": "x"}, cookies=hc).json()["detail"]["code"] == "BLOCKED_BY_YOU"
        # Earlier messages stay readable (and reportable).
        assert len(client.get(hmsg, cookies=hc).json()) == 1

        assert client.delete(f"/api/users/hosting/applications/{app_id}/block", cookies=hc).json()["blockedByMe"] is False
        assert client.post(rmsg, json={"body": "thanks"}, cookies=rc).status_code == 201

    def test_a_stranger_cannot_block_or_read_the_status(self, client, db_session: Session):
        from tests.test_host_offer_agreement_decisions import _submit_and_approve_application
        from tests.test_self_listing_restriction import _make_verified_renter

        host, listing_id = _make_host_and_listing(db_session, email="block-host2@test.com")
        renter = _make_verified_renter(db_session, email="block-renter2@test.com")
        app_id = _submit_and_approve_application(client, host, renter, listing_id)
        stranger = auth_user_cookie(_make_user(db_session, email="stranger@test.com"))
        assert client.put(f"/api/users/rentals/applications/{app_id}/block", cookies=stranger).status_code in (403, 404)
        assert client.put(f"/api/users/hosting/applications/{app_id}/block", cookies=stranger).status_code in (403, 404)
