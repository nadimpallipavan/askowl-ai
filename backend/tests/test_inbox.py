"""The Inbox: one conversation per customer, the right next step, who is handling it, and finishing it."""

import pytest

from app.services import notifications
from tests.conftest import signup
from tests.test_team import _join


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(notifications, "dispatch", lambda ticket_id: None)
    monkeypatch.setattr(notifications, "dispatch_customer_ack", lambda ticket_id: None)


def _ask(client, slug, q, chat_id=None, key=""):
    headers = {"X-Chat-Key": key} if key else {}
    body = {"question": q} | ({"chat_id": chat_id} if chat_id else {})
    return client.post(f"/api/public/{slug}/ask", json=body, headers=headers).json()


def _poll(client, slug, chat_id, key):
    return client.get(f"/api/public/{slug}/chats/{chat_id}?after=0", headers={"X-Chat-Key": key})


def _left(chat_id):
    """Pretend the visitor closed the page a minute ago."""
    from datetime import UTC, datetime, timedelta

    from app.db import session
    from app.db.models import Chat

    with session.SessionLocal() as db:
        db.get(Chat, chat_id).visitor_seen_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()


def _inbox(client, h, view="needs"):
    r = client.get(f"/api/inbox?view={view}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_one_conversation_per_chat_and_tests_stay_out(client, quiet):
    biz = signup(client, "Inbox Bistro", "boss@inboxbistro.com")
    slug, h = biz["org"]["slug"], biz["headers"]
    first = _ask(client, slug, "I want to talk to a person please")
    cid, key = first["chat_id"], first["chat_key"]
    _ask(client, slug, "Also, can a person call me about catering?", cid, key)
    client.post("/api/ask", json={"question": "I want to talk to a person"}, headers=h)  # Try it: a test

    items = _inbox(client, h)
    assert len(items) == 1  # two questions in one chat = one customer; the Try it test isn't here
    (c,) = items
    assert c["ref"] == f"chat:{cid}" and c["channel"] == "web" and c["questions"] == 2
    assert c["status"] == "open" and c["handler"] is None

    # While the visitor's page is open, the next step is to join the chat.
    _poll(client, slug, cid, key)
    c = _inbox(client, h)[0]
    assert c["online"] is True and c["next"] == "join"
    assert [x["ref"] for x in _inbox(client, h, "live")] == [f"chat:{cid}"]

    d = client.get(f"/api/inbox/chat:{cid}", headers=h).json()
    assert len(d["tickets"]) == 2 and d["chat"]["messages"]
    assert (
        client.get(
            f"/api/inbox/chat:{cid}", headers=signup(client, "Other Inbox", "x@xinbox.com")["headers"]
        ).status_code
        == 404
    )


def test_join_takes_the_conversation_and_done_finishes_it(client, quiet):
    boss = signup(client, "Claim Cafe", "boss@claimcafe.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    sam, _ = _join(client, h, "sam@claimcafe.com", "agent", "Sam")
    sh = sam["headers"]
    r = _ask(client, slug, "I want to talk to a person please")
    cid, key = r["chat_id"], r["chat_key"]

    assert client.post(f"/api/chats/{cid}/join", headers=sh).status_code == 200
    c = _inbox(client, h)[0]
    assert c["handler"]["name"] == "Sam"  # the boss sees who has it
    assert [x["ref"] for x in _inbox(client, sh, "mine")] == [f"chat:{cid}"]
    assert _inbox(client, h, "mine") == []
    assert client.post(f"/api/chats/{cid}/join", headers=h).status_code == 400  # only one person in a chat

    d = client.post(f"/api/inbox/chat:{cid}/done", json={"note": "Booked catering"}, headers=sh).json()
    assert d["status"] == "done" and d["chat"]["status"] == "closed"
    assert all(t["status"] == "closed" for t in d["tickets"])
    assert _inbox(client, h) == [] and [x["ref"] for x in _inbox(client, h, "done")] == [f"chat:{cid}"]
    assert "ended" in _poll(client, slug, cid, key).json()["messages"][-1]["text"]

    # Reopen brings it back.
    assert client.post(f"/api/inbox/chat:{cid}/reopen", headers=h).json()["status"] == "open"


def test_email_and_call_back_steps(client, mail, quiet):
    boss = signup(client, "Step Salon", "boss@stepsalon.com")
    h, slug = boss["headers"], boss["org"]["slug"]

    # Left an email and closed the page: reply by email.
    r = _ask(client, slug, "I want to talk to a person please")
    url = f"/api/public/{slug}/tickets/{r['ticket_id']}/contact"
    client.post(url, json={"key": r["contact_key"], "name": "Ana", "contact": "ana@example.com"})
    ref = f"chat:{r['chat_id']}"
    _left(r["chat_id"])
    c = next(x for x in _inbox(client, h) if x["ref"] == ref)
    assert c["next"] == "email" and c["name"] == "Ana" and c["email"] == "ana@example.com"
    mail.sent.clear()
    d = client.post(f"/api/inbox/{ref}/email", json={"body": "Yes, Saturday works.", "close": True}, headers=h)
    assert d.status_code == 200, d.text
    assert d.json()["status"] == "done" and d.json()["handler"]["name"]  # replying took it
    assert mail.sent[-1]["To"] == "ana@example.com"

    # Left a phone number: call back, then mark called.
    r = _ask(client, slug, "Can a person call me?")
    url = f"/api/public/{slug}/tickets/{r['ticket_id']}/contact"
    client.post(url, json={"key": r["contact_key"], "contact": "+1 561 555 0100"})
    ref = f"chat:{r['chat_id']}"
    _left(r["chat_id"])
    c = next(x for x in _inbox(client, h) if x["ref"] == ref)
    assert c["next"] == "call" and c["phone"] == "+15615550100"
    assert client.post(f"/api/inbox/{ref}/email", json={"body": "Hi"}, headers=h).status_code == 400
    d = client.post(f"/api/inbox/{ref}/called", json={"outcome": "Booked for Tuesday"}, headers=h).json()
    assert d["status"] == "done"
    assert any("Called back. Booked for Tuesday" in (e["body"] or "") for e in d["tickets"][-1]["events"])

    # No contact at all.
    r = _ask(client, slug, "I need a person")
    _left(r["chat_id"])
    c = next(x for x in _inbox(client, h) if x["ref"] == f"chat:{r['chat_id']}")
    assert c["next"] == "none"
    client.post(f"/api/inbox/chat:{r['chat_id']}/notes", json={"body": "Probably spam"}, headers=h)
    d = client.post(f"/api/inbox/chat:{r['chat_id']}/assign", json={"user_id": None}, headers=h)
    assert d.status_code == 200


def test_assign_and_bad_refs(client, quiet):
    boss = signup(client, "Assign Deli", "boss@assigndeli.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    sam, _ = _join(client, h, "sam@assigndeli.com", "agent", "Sam")
    r = _ask(client, slug, "I want to talk to a person please")
    ref = f"chat:{r['chat_id']}"
    d = client.post(f"/api/inbox/{ref}/assign", json={"user_id": sam["user"]["id"]}, headers=h).json()
    assert d["handler"]["name"] == "Sam"
    assert client.get("/api/inbox/counts", headers=sam["headers"]).json() == {"open": 1, "mine": 1, "late": 0}
    for bad in ("chat:abc", "nope:1", "ticket:999999"):
        assert client.get(f"/api/inbox/{bad}", headers=h).status_code == 404
    assert client.get("/api/inbox?view=everything", headers=h).status_code == 422
    assert client.get("/api/inbox").status_code == 401
