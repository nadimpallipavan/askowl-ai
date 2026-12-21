"""Handoff workflow: visitor contact details, assigning, notes, history and email alerts."""

import pytest

from app.services import notifications
from tests.conftest import signup
from tests.test_team import _join

HOURS_DOC = {"files": ("hours.md", b"# Opening hours\nWe are open 9am to 5pm, Monday to Saturday.", "text/markdown")}


@pytest.fixture
def sync_alerts(monkeypatch):
    """Send alerts right away (not in a background thread) so tests can check them."""
    monkeypatch.setattr(notifications, "dispatch", notifications.send_handoff_alert)
    notifications.alerts_per_org.clear()


def _ask(client, slug, q):
    return client.post(f"/api/public/{slug}/ask", json={"question": q}).json()


def test_visitor_leaves_contact(client):
    biz = signup(client, "Contact Cafe", "boss@contactcafe.com")
    slug, h = biz["org"]["slug"], biz["headers"]
    client.post("/api/documents", files=HOURS_DOC, headers=h)

    solved = _ask(client, slug, "What are your opening hours?")
    assert solved["handoff"] is False and "contact_key" not in solved
    r = _ask(client, slug, "I want to talk to a person please")
    assert r["handoff"] is True and len(r["contact_key"]) == 32
    tid, key = r["ticket_id"], r["contact_key"]

    url = f"/api/public/{slug}/tickets/{tid}/contact"
    assert client.post(url, json={"key": "0" * 32, "contact": "a@b.com"}).status_code == 404  # wrong code
    assert client.post(url, json={"key": key, "contact": "hello"}).status_code == 400  # not an email or phone
    other = signup(client, "Other Cafe", "boss@othercafe.com")
    bad = f"/api/public/{other['org']['slug']}/tickets/{tid}/contact"
    assert client.post(bad, json={"key": key, "contact": "a@b.com"}).status_code == 404  # another business
    ok = client.post(url, json={"key": key, "name": "  Ana   Diaz ", "contact": "+1 (561) 555-0199"})
    assert ok.status_code == 200

    t = client.get(f"/api/tickets/{tid}", headers=h).json()
    assert t["contact_name"] == "Ana Diaz" and t["contact"] == "+1 (561) 555-0199"
    assert t["events"][-1]["kind"] == "contact"
    assert client.get(f"/api/tickets/{tid}", headers=other["headers"]).status_code == 404


def test_assign_notes_and_history(client):
    boss = signup(client, "Assign Bakery", "boss@assignbakery.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    sam, _ = _join(client, h, "sam@assignbakery.com", "agent", "Sam")
    sh, sam_id = sam["headers"], sam["user"]["id"]
    tid = _ask(client, slug, "Can I speak to someone about a refund?")["ticket_id"]

    # Agents see the team list and can take a ticket.
    names = {m["name"] for m in client.get("/api/members", headers=sh).json()}
    assert "Sam" in names
    assert (
        client.post(f"/api/tickets/{tid}/assign", json={"user_id": sam_id}, headers=sh).json()["assigned_to"]["name"]
        == "Sam"
    )
    assert [t["id"] for t in client.get("/api/tickets?assigned=me", headers=sh).json()] == [tid]
    assert client.get("/api/tickets?assigned=me", headers=h).json() == []
    assert client.get("/api/tickets?assigned=none&status=handoff", headers=h).json() == []

    # Someone from another business can't be assigned.
    other = signup(client, "Not Bakery", "boss@notbakery.com")
    r = client.post(f"/api/tickets/{tid}/assign", json={"user_id": other["user"]["id"]}, headers=h)
    assert r.status_code == 400

    client.post(f"/api/tickets/{tid}/notes", json={"body": "Called back, left a voicemail."}, headers=sh)
    assert client.post(f"/api/tickets/{tid}/notes", json={"body": "   "}, headers=sh).status_code == 400
    client.patch(f"/api/tickets/{tid}", json={"status": "closed", "note": "Refund sent."}, headers=sh)
    client.patch(f"/api/tickets/{tid}", json={"status": "handoff", "note": ""}, headers=h)
    client.post(f"/api/tickets/{tid}/assign", json={"user_id": None}, headers=h)

    t = client.get(f"/api/tickets/{tid}", headers=h).json()
    assert [(e["kind"], e["author"]) for e in t["events"]] == [
        ("assigned", "Sam"),
        ("note", "Sam"),
        ("closed", "Sam"),
        ("reopened", "boss@assignbakery.com"),
        ("assigned", "boss@assignbakery.com"),
    ]
    assert t["events"][2]["body"] == "Refund sent." and t["note"] == "Refund sent."
    assert t["status"] == "handoff" and t["assigned_to"] is None

    # Removing a member keeps the history (their name stays) and unassigns their tickets.
    client.post(f"/api/tickets/{tid}/assign", json={"user_id": sam_id}, headers=h)
    client.delete(f"/api/team/members/{sam_id}", headers=h)
    t = client.get(f"/api/tickets/{tid}", headers=h).json()
    assert t["assigned_to"] is None and t["events"][1]["author"] == "Sam"


def test_handoff_alert_emails(client, mail, sync_alerts):
    boss = signup(client, "Alert Diner", "boss@alertdiner.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    sam, _ = _join(client, h, "sam@alertdiner.com", "agent", "Sam")
    client.post("/api/documents", files=HOURS_DOC, headers=h)
    mail.sent.clear()

    _ask(client, slug, "What are your opening hours?")  # answered: no email
    assert mail.sent == []
    client.post("/api/ask", json={"question": "I want a human"}, headers=h)  # Try it page: no email
    assert mail.sent == []

    _ask(client, slug, "I need to talk to a real person <b>now</b>")
    assert sorted(m["To"] for m in mail.sent) == ["boss@alertdiner.com", "sam@alertdiner.com"]
    msg = mail.sent[0]
    assert "[Alert Diner]" in msg["Subject"]
    html = msg.get_body(preferencelist=("html",)).get_content()
    assert "&lt;b&gt;now&lt;/b&gt;" in html and "<b>now</b>" not in html
    assert "asked to talk to a person" in html and "couldn't answer" not in html

    # Sam turns alerts off in My account.
    me = client.patch("/api/auth/me", json={"notify_handoffs": False}, headers=sam["headers"]).json()
    assert me["user"]["notify_handoffs"] is False
    mail.sent.clear()
    _ask(client, slug, "Let me speak to a person")
    assert [m["To"] for m in mail.sent] == ["boss@alertdiner.com"]

    # At most 10 alert emails an hour per business, however many questions come in.
    mail.sent.clear()
    for i in range(15):
        _ask(client, slug, f"Talk to a person please, question {i}")
    assert len(mail.sent) == 8  # 2 already sent this hour + 8 more = 10


def test_old_database_gets_ticket_columns(tmp_path):
    from sqlalchemy import create_engine, inspect, text

    from app.db import session

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(254))"))
        conn.execute(text("CREATE TABLE tickets (id INTEGER PRIMARY KEY, question TEXT)"))
        conn.execute(text("INSERT INTO users (email) VALUES ('a@b.com')"))
        conn.execute(text("INSERT INTO tickets (question) VALUES ('old question')"))
        session._add_missing_columns(conn)  # noqa: SLF001
    cols = {c["name"] for c in inspect(engine).get_columns("tickets")}
    assert {"assigned_to_id", "contact_name", "contact"} <= cols
    with engine.connect() as conn:
        assert conn.execute(text("SELECT notify_handoffs FROM users")).scalar_one() in (1, True)
        assert conn.execute(text("SELECT contact, assigned_to_id FROM tickets")).one() == ("", None)
