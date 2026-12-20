"""Customers who were passed to the team hear back by email: a confirmation, the team's reply, and "it's done"."""

import pytest

from app.services import notifications
from tests.conftest import signup


@pytest.fixture
def sync_mail(monkeypatch, mail):
    """Send the customer confirmation right away (not in a background thread)."""
    monkeypatch.setattr(notifications, "dispatch_customer_ack", notifications.send_customer_ack)
    monkeypatch.setattr(notifications, "dispatch", lambda ticket_id: None)  # team alerts are tested elsewhere
    notifications.customer_acks_per_org.clear()
    return mail


def _handoff(client, slug, contact="ana@example.com", name="Ana"):
    r = client.post(f"/api/public/{slug}/ask", json={"question": "I want to talk to a person please"}).json()
    assert r["handoff"] is True
    if contact:
        url = f"/api/public/{slug}/tickets/{r['ticket_id']}/contact"
        assert client.post(url, json={"key": r["contact_key"], "name": name, "contact": contact}).status_code == 200
    return r["ticket_id"]


def _to(msg):
    return msg["To"]


def test_customer_gets_confirmation_then_reply(client, sync_mail):
    biz = signup(client, "Reply Dental", "boss@replydental.com")
    slug, h = biz["org"]["slug"], biz["headers"]
    tid = _handoff(client, slug)

    # 1. "We got your question", from the business's name, with nothing the visitor typed in it.
    ack = [m for m in sync_mail.sent if _to(m) == "ana@example.com"]
    assert len(ack) == 1
    assert "Reply Dental" in ack[0]["From"] and "Reply Dental" in ack[0]["Subject"]
    assert "talk to a person" not in ack[0].get_body(("plain",)).get_content()

    # Leaving the same address again doesn't send a second confirmation.
    t = client.get(f"/api/tickets/{tid}", headers=h).json()
    assert t["email_on"] is True

    # 2. The team replies from the ticket: emailed to the customer, replies go to the agent.
    sync_mail.sent.clear()
    r = client.post(f"/api/tickets/{tid}/reply", json={"body": "Hi Ana, we can see you Friday at 3."}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "handoff"  # still open: "Send reply" doesn't close it
    (msg,) = sync_mail.sent
    assert _to(msg) == "ana@example.com" and msg["Reply-To"] == "boss@replydental.com"
    text = msg.get_body(("plain",)).get_content()
    assert "Friday at 3" in text and "talk to a person" in text  # their question is quoted for context
    assert r.json()["events"][-1]["kind"] == "reply"

    # 3. "Send and mark done" replies and closes.
    sync_mail.sent.clear()
    r = client.post(f"/api/tickets/{tid}/reply", json={"body": "See you Friday!", "close": True}, headers=h).json()
    assert r["status"] == "closed" and len(sync_mail.sent) == 1


def test_mark_done_can_email_customer(client, sync_mail):
    biz = signup(client, "Done Salon", "boss@donesalon.com")
    slug, h = biz["org"]["slug"], biz["headers"]
    tid = _handoff(client, slug)
    sync_mail.sent.clear()

    r = client.patch(
        f"/api/tickets/{tid}", json={"status": "closed", "note": "Fixed", "notify_customer": True}, headers=h
    )
    assert r.status_code == 200 and r.json()["status"] == "closed"
    (msg,) = sync_mail.sent
    assert _to(msg) == "ana@example.com" and "taken care of" in msg["Subject"]
    assert [e["kind"] for e in r.json()["events"]][-2:] == ["notified", "closed"]

    # Closing without the tick sends nothing.
    tid2 = _handoff(client, slug, contact="ben@example.com", name="Ben")
    sync_mail.sent.clear()
    client.patch(f"/api/tickets/{tid2}", json={"status": "closed"}, headers=h)
    assert sync_mail.sent == []


def test_spanish_customer_gets_spanish_emails(client, sync_mail):
    from app.db import session
    from app.db.models import Ticket

    biz = signup(client, "Clinica Sol", "boss@clinicasol.com")
    slug, h = biz["org"]["slug"], biz["headers"]
    r = client.post(f"/api/public/{slug}/ask", json={"question": "I want to talk to a person please"}).json()
    with session.SessionLocal() as db:
        db.get(Ticket, r["ticket_id"]).lang = "es"
        db.commit()
    url = f"/api/public/{slug}/tickets/{r['ticket_id']}/contact"
    client.post(url, json={"key": r["contact_key"], "contact": "luis@example.com"})
    assert sync_mail.sent[-1]["Subject"].startswith("Recibimos su pregunta")
    client.patch(f"/api/tickets/{r['ticket_id']}", json={"status": "closed", "notify_customer": True}, headers=h)
    assert "resuelta" in sync_mail.sent[-1]["Subject"]


def test_no_email_address_or_no_email_service(client, mail, monkeypatch):
    from app.core import config

    biz = signup(client, "Phone Only Plumbing", "boss@phoneonly.com")
    slug, h = biz["org"]["slug"], biz["headers"]
    tid = _handoff(client, slug, contact="+1 561 555 0100")
    r = client.post(f"/api/tickets/{tid}/reply", json={"body": "Hello"}, headers=h)
    assert r.status_code == 400 and "email address" in r.json()["detail"]

    # A failed "it's done" email leaves the ticket open, so nothing is silently lost.
    tid = _handoff(client, slug, contact="cara@example.com")
    monkeypatch.setattr(config, "SMTP_HOST", "")
    r = client.patch(f"/api/tickets/{tid}", json={"status": "closed", "notify_customer": True}, headers=h)
    assert r.status_code == 400 and "isn't set up" in r.json()["detail"]
    assert client.get(f"/api/tickets/{tid}", headers=h).json()["status"] == "handoff"
    assert client.get(f"/api/tickets/{tid}", headers=h).json()["email_on"] is False

    # Another business can't reply on this ticket.
    other = signup(client, "Other Plumbing", "boss@otherplumbing.com")
    assert client.post(f"/api/tickets/{tid}/reply", json={"body": "Hi"}, headers=other["headers"]).status_code == 404


def test_reply_shows_in_open_website_chat(client, sync_mail):
    biz = signup(client, "Chat Reply Cafe", "boss@chatreplycafe.com")
    slug, h = biz["org"]["slug"], biz["headers"]
    r = client.post(f"/api/public/{slug}/ask", json={"question": "I want to talk to a person please"}).json()
    cid, key, tid = r["chat_id"], r["chat_key"], r["ticket_id"]
    url = f"/api/public/{slug}/tickets/{tid}/contact"
    client.post(url, json={"key": r["contact_key"], "contact": "dee@example.com"})
    assert client.post(f"/api/tickets/{tid}/reply", json={"body": "We're open till 9."}, headers=h).status_code == 200
    seen = client.get(f"/api/public/{slug}/chats/{cid}?after=0", headers={"X-Chat-Key": key}).json()
    assert seen["messages"][-1]["text"] == "We're open till 9."
