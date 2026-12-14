"""Online booking: settings, free times, no double booking, time zones, emails and the calendar feed."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.services import notifications
from tests.conftest import signup
from tests.test_team import _join

NY = ZoneInfo("America/New_York")
EVERY_DAY = [{"day": d, "start": "09:00", "end": "17:00"} for d in range(7)]


def _setup(client, name, email, **extra):
    boss = signup(client, name, email)
    h = boss["headers"]
    settings = {
        "enabled": True,
        "timezone": "America/New_York",
        "min_notice_hours": 0,
        "days_ahead": 30,
        "hours": EVERY_DAY,
    } | extra
    assert client.put("/api/booking/settings", json=settings, headers=h).status_code == 200
    svc = client.post(
        "/api/booking/services", json={"name": "Cleaning", "duration_minutes": 60, "price": "$99"}, headers=h
    ).json()
    return boss, h, boss["org"]["slug"], svc["id"]


def _day(n=3):
    return (datetime.now(NY) + timedelta(days=n)).date()


def _at(d, hh, mm=0):
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=NY).isoformat()


def test_free_times_and_no_double_booking(client):
    boss, h, slug, sid = _setup(client, "Book Dental", "boss@bookdental.com")
    d = _day()
    days = client.get(f"/api/public/{slug}/slots?service_id={sid}&start={d}&days=1").json()
    labels = [s["label"] for s in days[0]["slots"]]
    assert labels[0] == "9:00 AM" and labels[-1] == "4:00 PM" and len(labels) == 15  # 60-min visits, every 30 min

    person = {"service_id": sid, "start": _at(d, 9), "name": "Ana Diaz", "contact": "ana@example.com"}
    r = client.post(f"/api/public/{slug}/appointments", json=person)
    assert r.status_code == 201 and r.json()["service"] == "Cleaning" and "9:00 AM" in r.json()["when"]
    again = client.post(f"/api/public/{slug}/appointments", json=person | {"name": "Bo"})
    assert again.status_code == 400 and "taken" in again.json()["detail"]  # same time
    overlap = client.post(f"/api/public/{slug}/appointments", json=person | {"start": _at(d, 9, 30)})
    assert overlap.status_code == 400  # 9:30 overlaps the 9:00-10:00 visit
    left = client.get(f"/api/public/{slug}/slots?service_id={sid}&start={d}&days=1").json()[0]["slots"]
    assert len(left) == 13 and left[0]["label"] == "10:00 AM"

    # Outside opening hours, too far ahead, in the past, or a bad contact: refused.
    assert client.post(f"/api/public/{slug}/appointments", json=person | {"start": _at(d, 8)}).status_code == 400
    far = _day(40)
    assert client.post(f"/api/public/{slug}/appointments", json=person | {"start": _at(far, 11)}).status_code == 400
    past = _day(-2)
    assert client.post(f"/api/public/{slug}/appointments", json=person | {"start": _at(past, 11)}).status_code == 400
    bad = client.post(f"/api/public/{slug}/appointments", json=person | {"start": _at(d, 13), "contact": "hello"})
    assert bad.status_code == 400 and "email" in bad.json()["detail"]

    # The team sees it; cancelling frees the time again.
    upcoming = client.get("/api/appointments", headers=h).json()
    assert [(a["customer_name"], a["service"], a["channel"]) for a in upcoming] == [("Ana Diaz", "Cleaning", "web")]
    client.post(f"/api/appointments/{upcoming[0]['id']}/cancel", headers=h)
    assert client.get("/api/appointments", headers=h).json() == []
    assert len(client.get("/api/appointments?scope=cancelled", headers=h).json()) == 1
    assert len(client.get(f"/api/public/{slug}/slots?service_id={sid}&start={d}&days=1").json()[0]["slots"]) == 15


def test_minimum_notice_and_closed_days(client):
    boss, h, slug, sid = _setup(
        client,
        "Notice Salon",
        "boss@noticesalon.com",
        min_notice_hours=24 * 3,
        hours=[{"day": 0, "start": "10:00", "end": "12:00"}],  # Mondays only
    )
    week = client.get(f"/api/public/{slug}/slots?service_id={sid}&days=14").json()
    for day in week:
        d = datetime.fromisoformat(day["date"])
        if day["slots"]:
            assert d.weekday() == 0 and [s["label"] for s in day["slots"]] == ["10:00 AM", "10:30 AM", "11:00 AM"]
            assert d.date() >= (datetime.now(NY) + timedelta(days=2)).date()  # never inside the 3-day notice
        else:
            assert d.weekday() != 0 or d.date() <= (datetime.now(NY) + timedelta(days=3)).date()


def test_settings_rules_roles_and_other_businesses(client):
    boss, h, slug, sid = _setup(client, "Rules Spa", "boss@rulesspa.com")
    bad_tz = client.put(
        "/api/booking/settings", headers=h, json={"enabled": True, "timezone": "Mars/Base", "hours": []}
    )
    assert bad_tz.status_code == 400
    bad_hours = client.put(
        "/api/booking/settings",
        headers=h,
        json={"enabled": True, "timezone": "America/Chicago", "hours": [{"day": 1, "start": "17:00", "end": "09:00"}]},
    )
    assert bad_hours.status_code == 400 and "closing time" in bad_hours.json()["detail"]

    agent, _ = _join(client, h, "al@rulesspa.com", "agent", "Al")
    ah = agent["headers"]
    assert client.get("/api/booking/settings", headers=ah).status_code == 200
    assert (
        client.post("/api/booking/services", json={"name": "X", "duration_minutes": 30}, headers=ah).status_code == 403
    )
    assert client.get("/api/booking/calendar", headers=ah).status_code == 403
    # Agents book for callers, even outside hours (but never on top of another booking).
    d = _day(4)
    staff = {"service_id": sid, "start": _at(d, 19), "name": "Walk In", "contact": "+1 561 555 0100"}
    assert client.post("/api/appointments", json=staff, headers=ah).status_code == 400
    assert client.post("/api/appointments", json=staff | {"outside_hours": True}, headers=ah).status_code == 201
    clash = client.post("/api/appointments", json=staff | {"outside_hours": True, "start": _at(d, 19, 30)}, headers=ah)
    assert clash.status_code == 400
    past = staff | {"outside_hours": True, "start": _at(_day(-1), 19)}
    r = client.post("/api/appointments", json=past, headers=ah)
    assert r.status_code == 400 and "already passed" in r.json()["detail"]

    other, oh, oslug, osid = _setup(client, "Other Spa", "boss@otherspa.com")
    steal = {"service_id": sid, "start": _at(d, 11), "name": "X", "contact": "x@y.com"}
    assert client.post(f"/api/public/{oslug}/appointments", json=steal).status_code == 400  # not their service
    assert client.get(f"/api/public/{oslug}/slots?service_id={sid}").status_code == 404
    assert client.get("/api/appointments", headers=oh).json() == []

    # Booking switched off: the chat doesn't offer it and booking is refused.
    client.put(
        "/api/booking/settings", headers=h, json={"enabled": False, "timezone": "America/New_York", "hours": EVERY_DAY}
    )
    assert client.get(f"/api/public/{slug}/booking").json() == {"enabled": False, "services": []}
    assert client.post(f"/api/public/{slug}/appointments", json=steal | {"service_id": sid}).status_code == 404


def test_chat_recognises_booking_requests(client):
    boss, h, slug, sid = _setup(client, "Chat Barber", "boss@chatbarber.com")
    cfg = client.get(f"/api/public/{slug}/config").json()
    assert cfg["booking"] is True
    for q in (
        "Can I book an appointment?",
        "I'd like to schedule a visit... schedule a cleaning",
        "Do you have free slots?",
    ):
        assert client.post(f"/api/public/{slug}/ask", json={"question": q}).json().get("booking") is True, q
    for q in ("I need to cancel my appointment", "What are your opening hours?"):
        assert not client.post(f"/api/public/{slug}/ask", json={"question": q}).json().get("booking"), q
    opts = client.get(f"/api/public/{slug}/booking").json()
    assert opts["enabled"] and opts["services"][0]["name"] == "Cleaning" and opts["services"][0]["price"] == "$99"


@pytest.fixture
def sync_booking_mail(monkeypatch):
    monkeypatch.setattr(notifications, "dispatch_booking", notifications.send_booking_emails)
    notifications.booking_alerts_per_org.clear()


def test_booking_emails(client, mail, sync_booking_mail):
    boss, h, slug, sid = _setup(client, "Mail Clinic", "boss@mailclinic.com")
    mail.sent.clear()
    d = _day(5)
    client.post(
        f"/api/public/{slug}/appointments",
        json={"service_id": sid, "start": _at(d, 14), "name": "Ana <b>", "contact": "ana@example.com"},
    )
    to = sorted(m["To"] for m in mail.sent)
    assert to == ["ana@example.com", "boss@mailclinic.com"]
    confirm = next(m for m in mail.sent if m["To"] == "ana@example.com")
    assert "2:00 PM" in confirm["Subject"] and "Mail Clinic" in confirm["Subject"]
    assert "Ana &lt;b&gt;" in confirm.get_body(preferencelist=("html",)).get_content()
    mail.sent.clear()
    client.post(
        f"/api/public/{slug}/appointments",
        json={"service_id": sid, "start": _at(d, 16), "name": "Bo", "contact": "561-555-0101"},
    )
    assert [m["To"] for m in mail.sent] == ["boss@mailclinic.com"]  # phone number: only the team is emailed


def test_calendar_feed(client):
    boss, h, slug, sid = _setup(client, "Feed Studio", "boss@feedstudio.com")
    d = _day(6)
    client.post(
        f"/api/public/{slug}/appointments",
        json={"service_id": sid, "start": _at(d, 10), "name": "Ana, Diaz", "contact": "ana@example.com"},
    )
    url = client.get("/api/booking/calendar", headers=h).json()["url"]
    path = "/api/public/calendar/" + url.split("/calendar/")[1]
    r = client.get(path)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    body = r.text
    assert body.startswith("BEGIN:VCALENDAR\r\n") and "SUMMARY:Cleaning: Ana\\, Diaz" in body
    start_utc = datetime(d.year, d.month, d.day, 10, tzinfo=NY).astimezone(ZoneInfo("UTC")).strftime("%Y%m%dT%H%M%SZ")
    assert f"DTSTART:{start_utc}" in body and "STATUS:CONFIRMED" in body
    assert all(len(line.encode()) <= 75 for line in body.split("\r\n"))
    new = client.post("/api/booking/calendar/renew", headers=h).json()["url"]
    assert client.get(path).status_code == 404  # old link stops working
    assert client.get("/api/public/calendar/" + new.split("/calendar/")[1]).status_code == 200
    assert client.get("/api/public/calendar/not-a-token.ics").status_code == 404
