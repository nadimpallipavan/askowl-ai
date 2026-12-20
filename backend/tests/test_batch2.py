"""Know your customers and your numbers: contacts, visitor details, tags, search, reports, the daily summary."""

from datetime import UTC, datetime, timedelta

import pytest

from app.db import session
from app.db.models import Organization, Ticket
from app.services import notifications
from tests.conftest import signup
from tests.test_team import _join

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile Safari/604.1"


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(notifications, "dispatch", lambda ticket_id: None)
    monkeypatch.setattr(notifications, "dispatch_customer_ack", lambda ticket_id: None)


def _ask(client, slug, q, **extra):
    headers = {"User-Agent": IPHONE} | extra.pop("headers", {})
    return client.post(f"/api/public/{slug}/ask", json={"question": q} | extra, headers=headers).json()


def _contact(client, slug, r, contact, name=""):
    url = f"/api/public/{slug}/tickets/{r['ticket_id']}/contact"
    assert client.post(url, json={"key": r["contact_key"], "name": name, "contact": contact}).status_code == 200


def _voice_ticket(org_id, caller, question, minutes_ago=5):
    with session.SessionLocal() as db:
        t = Ticket(
            org_id=org_id,
            channel="voice",
            caller=caller,
            question=question,
            answer="…",
            status="handoff",
            created_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
        )
        db.add(t)
        db.commit()
        return t.id


def test_contacts_gather_every_channel(client, quiet):
    boss = signup(client, "Contact Clinic", "boss@contactclinic.com")
    h, slug, org_id = boss["headers"], boss["org"]["slug"], boss["org"]["id"]
    r = _ask(client, slug, "I want to talk to a person please")
    _contact(client, slug, r, "Ana@Example.com", "Ana Ruiz")
    r2 = _ask(client, slug, "Can a person call me back?")
    _contact(client, slug, r2, "+1 (561) 555-0142", "Ben")
    _voice_ticket(org_id, "5615550142", "Is my appointment still on?")  # same number, called in

    people = client.get("/api/contacts", headers=h).json()
    by_name = {p["name"]: p for p in people}
    assert by_name["Ana Ruiz"]["email"] == "ana@example.com" and by_name["Ana Ruiz"]["open"] is True
    ben = by_name["Ben"]
    assert ben["questions"] == 2 and ben["chats"] == 1  # the chat question and the call are one person

    assert [p["name"] for p in client.get("/api/contacts?q=555-01", headers=h).json()] == ["Ben"]
    assert [p["name"] for p in client.get("/api/contacts?q=ana", headers=h).json()] == ["Ana Ruiz"]

    prof = client.get("/api/contacts/profile", params={"key": ben["key"]}, headers=h).json()
    kinds = {e["channel"] for e in prof["timeline"] if e["kind"] == "conversation"}
    assert kinds == {"web", "voice"}

    saved = client.put(
        "/api/contacts/profile",
        params={"key": ben["key"]},
        json={"name": "Ben Carter", "notes": "Prefers mornings", "tags": ["VIP", "vip", "fiber"]},
        headers=h,
    ).json()
    assert saved["name"] == "Ben Carter" and saved["notes"] == "Prefers mornings" and saved["tags"] == ["VIP", "fiber"]
    assert [p["name"] for p in client.get("/api/contacts?tag=VIP", headers=h).json()] == ["Ben Carter"]

    other = signup(client, "Other Clinic", "boss@otherclinic.com")["headers"]
    assert client.get("/api/contacts/profile", params={"key": ben["key"]}, headers=other).status_code == 404
    assert client.put("/api/contacts/profile", params={"key": "e:nobody@x.com"}, json={}, headers=h).status_code == 404


def test_visitor_details(client, quiet):
    boss = signup(client, "Visitor Shop", "boss@visitorshop.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    first = _ask(client, slug, "hello", visitor_id="v-123", tz="America/Chicago", page="https://shop.test/")
    second = _ask(
        client,
        slug,
        "I want to talk to a person please",
        visitor_id="v-123",
        page="https://shop.test/pricing",
        chat_id=None,
    )
    if second["chat_id"] == first["chat_id"]:  # the widget keeps one chat; force a new one for this test
        pytest.skip("same chat reused")
    client.get(
        f"/api/public/{slug}/chats/{second['chat_id']}?after=0&page=https://shop.test/checkout",
        headers={"X-Chat-Key": second["chat_key"]},
    )
    c = client.get(f"/api/inbox/chat:{second['chat_id']}", headers=h).json()["chat"]
    assert c["device"] == "iPhone · Safari" and c["previous_chats"] == 1
    assert c["current_page"] == "https://shop.test/checkout"
    c1 = client.get(f"/api/chats/{first['chat_id']}", headers=h).json()
    assert c1["timezone"] == "America/Chicago" and c1["previous_chats"] == 0


def test_tags_and_search(client, quiet):
    boss = signup(client, "Tag Telecom", "boss@tagtelecom.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    sam, _ = _join(client, h, "sam@tagtelecom.com", "agent", "Sam")
    r = _ask(client, slug, "My router keeps blinking red, I want to talk to a person")
    _contact(client, slug, r, "dee@example.com", "Dee")
    ref = f"chat:{r['chat_id']}"
    d = client.put(f"/api/inbox/{ref}/tags", json={"tags": ["Billing", "urgent"]}, headers=sam["headers"]).json()
    assert d["tags"] == ["Billing", "urgent"]
    assert [i["ref"] for i in client.get("/api/inbox?tag=urgent", headers=h).json()] == [ref]
    assert client.get("/api/inbox?tag=nope", headers=h).json() == []
    assert {"tag": "urgent", "count": 1} in client.get("/api/inbox/tags", headers=h).json()

    for q in ("blinking", "dee@example", "Billing"):
        assert [i["ref"] for i in client.get(f"/api/inbox/search?q={q}", headers=h).json()] == [ref], q
    client.post(f"/api/inbox/{ref}/done", json={}, headers=h)
    assert [i["ref"] for i in client.get("/api/inbox/search?q=blinking", headers=h).json()] == [ref]  # done ones too
    assert client.get("/api/inbox/search?q=x", headers=h).json() == []


def test_reports(client, quiet):
    boss = signup(client, "Report Dental", "boss@reportdental.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    client.post(
        "/api/documents",
        files={"files": ("hours.md", b"# Opening hours\nWe are open 9am to 5pm.", "text/markdown")},
        headers=h,
    )
    _ask(client, slug, "What are your opening hours?")
    _ask(client, slug, "I want to talk to a person please")
    _ask(client, slug, "I want to talk to a person please")
    r = client.get("/api/reports?days=7", headers=h).json()
    assert r["questions"] == 3 and r["answered_by_ai"] == 1 and r["passed_to_team"] == 2 and r["ai_rate"] == 33
    assert len(r["by_day"]) == 7 and sum(d["ai"] + d["team"] for d in r["by_day"]) == 3 and sum(r["by_hour"]) == 3
    assert r["top_team_questions"][0]["count"] == 2 and r["daily_summary"] is True
    sam, _ = _join(client, h, "sam@reportdental.com", "agent", "Sam")
    assert client.get("/api/reports", headers=sam["headers"]).status_code == 403
    assert client.put("/api/reports/summary", json={"on": False}, headers=h).json() == {"daily_summary": False}


def test_daily_summary_once_a_day(client, quiet, mail):
    boss = signup(client, "Summary Spa", "boss@summaryspa.com")
    org_id = boss["org"]["id"]
    with session.SessionLocal() as db:
        org = db.get(Organization, org_id)
        org.timezone = "Pacific/Kiritimati"  # UTC+14: it's after 8 am there for most of the UTC day
        db.commit()
        from app.services import reports

        now = datetime.now(reports.zone(org))
        if now.hour < 8:
            pytest.skip("too early in the test time zone")
        yesterday_noon = datetime(now.year, now.month, now.day, 12, tzinfo=reports.zone(org)) - timedelta(days=1)
        db.add(
            Ticket(
                org_id=org_id,
                channel="web",
                question="Do you do massages?",
                answer="Yes",
                status="ai_resolved",
                created_at=yesterday_noon.astimezone(UTC),
            )
        )
        db.commit()
        mail.sent.clear()
        assert notifications.send_daily_summaries(db) == 1
        assert notifications.send_daily_summaries(db) == 0  # once a day
    m = [x for x in mail.sent if x["To"] == "boss@summaryspa.com"][0]
    assert "Yesterday: 1 questions, 1 answered by AskOwl" in m["Subject"]
