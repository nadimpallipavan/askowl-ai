"""Receptionist follow-up: the customer's own change/cancel page, day-before reminders, and call summaries."""

import re
from datetime import UTC, datetime, timedelta

import pytest

from app.db import session
from app.db.models import Appointment, Organization, VoiceCall
from app.services import notifications
from tests.conftest import signup
from tests.test_booking import _at, _day, _setup
from tests.test_team import _join


@pytest.fixture
def sync_mail(monkeypatch, mail):
    monkeypatch.setattr(
        notifications, "dispatch_booking", lambda i, team=True: notifications.send_booking_emails(i, team)
    )
    monkeypatch.setattr(notifications, "dispatch_call_summary", notifications.send_call_summary)
    monkeypatch.setattr(notifications._pool, "submit", lambda fn, *a: fn(*a))  # background emails run at once
    notifications.booking_alerts_per_org.clear()
    return mail


def _book(client, slug, sid, d, hh, contact="ana@example.com"):
    r = client.post(
        f"/api/public/{slug}/appointments",
        json={"service_id": sid, "start": _at(d, hh), "name": "Ana Diaz", "contact": contact},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _link(mail_msg) -> tuple[str, str]:
    text = mail_msg.get_body(("plain",)).get_content()
    m = re.search(r"/book/\?a=(\d+)&k=([0-9a-f]{32})", text)
    assert m, text
    return m.group(1), m.group(2)


def test_customer_moves_and_cancels_their_booking(client, sync_mail):
    _boss, h, slug, sid = _setup(client, "Manage Dental", "boss@managedental.com")
    d = _day(3)
    _book(client, slug, sid, d, 9)
    confirm = [m for m in sync_mail.sent if m["To"] == "ana@example.com"][0]
    assert "Change or cancel" in confirm.get_body(("html",)).get_content()
    aid, key = _link(confirm)

    page = client.get(f"/api/public/manage/{aid}?k={key}").json()
    assert page["business"] == "Manage Dental" and page["status"] == "booked" and page["can_change"] is True
    assert client.get(f"/api/public/manage/{aid}?k={'0' * 32}").status_code == 404

    # Move to 11:00: the 9:00 slot is free again, the team is told, and the customer gets a new confirmation.
    sync_mail.sent.clear()
    moved = client.post(f"/api/public/manage/{aid}/reschedule?k={key}", json={"start": _at(d, 11)})
    assert moved.status_code == 200, moved.text
    assert "11:00" in moved.json()["when"]
    slots = client.get(f"/api/public/{slug}/slots?service_id={sid}&start={d}&days=1").json()[0]["slots"]
    labels = [s["label"] for s in slots]
    assert "9:00 AM" in labels and "11:00 AM" not in labels
    to = [m["To"] for m in sync_mail.sent]
    assert "ana@example.com" in to and "boss@managedental.com" in to
    assert any("moved their booking" in m["Subject"] for m in sync_mail.sent)

    # A taken time is refused.
    _book(client, slug, sid, d, 14, contact="ben@example.com")
    assert client.post(f"/api/public/manage/{aid}/reschedule?k={key}", json={"start": _at(d, 14)}).status_code == 400

    # Cancel.
    sync_mail.sent.clear()
    done = client.post(f"/api/public/manage/{aid}/cancel?k={key}").json()
    assert done["status"] == "cancelled" and done["can_change"] is False
    assert any("cancelled their booking" in m["Subject"] for m in sync_mail.sent)
    assert client.post(f"/api/public/manage/{aid}/cancel?k={key}").status_code == 400

    # Within an hour of the start it can't be changed online.
    with session.SessionLocal() as db:
        a = db.get(Appointment, int(aid))
        a.status, a.start_at = "booked", datetime.now(UTC) + timedelta(minutes=30)
        db.commit()
    assert client.get(f"/api/public/manage/{aid}?k={key}").json()["can_change"] is False


def test_day_before_reminders(client, sync_mail):
    boss, h, slug, sid = _setup(client, "Remind Salon", "boss@remindsalon.com")
    early = _book(client, slug, sid, _day(3), 10)  # booked well ahead: gets a reminder
    late = _book(client, slug, sid, _day(3), 12, contact="ben@example.com")  # booked "just now": no reminder
    phone = _book(client, slug, sid, _day(3), 14, contact="+1 561 555 0100")  # no email: no reminder
    now = datetime.now(UTC)
    with session.SessionLocal() as db:
        for aid, start, made in (
            (early, now + timedelta(hours=20), now - timedelta(days=2)),
            (late, now + timedelta(hours=5), now),  # booked 5 hours ahead: the confirmation is enough
            (phone, now + timedelta(hours=20), now - timedelta(days=2)),
        ):
            a = db.get(Appointment, aid)
            a.start_at, a.created_at = start, made
        db.commit()
        sync_mail.sent.clear()
        assert notifications.send_reminders(db) == 1
        assert notifications.send_reminders(db) == 0  # once
    (m,) = sync_mail.sent
    assert m["To"] == "ana@example.com" and m["Subject"].startswith("Reminder: Cleaning at Remind Salon")
    assert "/book/?a=" in m.get_body(("plain",)).get_content()

    # Turned off: no reminders.
    settings = client.get("/api/booking/settings", headers=h).json()
    assert settings["reminders"] is True
    client.put("/api/booking/settings", json=settings | {"reminders": False}, headers=h)
    with session.SessionLocal() as db:
        a = db.get(Appointment, early)
        a.reminder_sent_at = None
        db.commit()
        assert notifications.send_reminders(db) == 0


def test_call_summary_email(client, sync_mail):
    boss = signup(client, "Call Plumbing", "boss@callplumbing.com")
    h = boss["headers"]
    _join(client, h, "sam@callplumbing.com", "agent", "Sam")
    with session.SessionLocal() as db:
        c = VoiceCall(
            org_id=boss["org"]["id"],
            call_id="CA1",
            provider="twilio",
            caller="+15615550100",
            turns=2,
            duration_seconds=95,
            status="completed",
            outcome="answered",
            summary="Asked about the call-out fee.",
        )
        t = VoiceCall(
            org_id=boss["org"]["id"],
            call_id="CA2",
            provider="test",
            caller="",
            turns=2,
            status="completed",
            summary="Test call.",
        )
        db.add_all([c, t])
        db.commit()
        cid, tid = c.id, t.id
    sync_mail.sent.clear()
    assert notifications.send_call_summary(cid) == 1  # the owner, not the agent
    m = sync_mail.sent[0]
    assert m["To"] == "boss@callplumbing.com" and "Call from +15615550100 (1 min 35 s)" in m["Subject"]
    assert notifications.send_call_summary(tid) == 0  # test calls don't email

    assert client.patch("/api/auth/me", json={"notify_calls": False}, headers=h).json()["user"]["notify_calls"] is False
    notifications.booking_alerts_per_org.clear()
    assert notifications.send_call_summary(cid) == 0
    with session.SessionLocal() as db:
        assert db.get(Organization, boss["org"]["id"]) is not None
