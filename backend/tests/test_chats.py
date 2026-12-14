"""Live chat: website visitors talk to AskOwl, the team joins, replies, hands back, or ends the chat."""

from app.db import session
from app.db.models import Ticket
from tests.conftest import signup
from tests.test_team import _join

HOURS = {"files": ("hours.md", b"# Opening hours\nWe are open 9am to 5pm, Monday to Saturday.", "text/markdown")}


def _biz(client, name, email):
    boss = signup(client, name, email)
    client.post("/api/documents", files=HOURS, headers=boss["headers"])
    return boss, boss["headers"], boss["org"]["slug"]


def _ask(client, slug, question, chat_id=None, key=""):
    headers = {"X-Chat-Key": key} if key else {}
    body = {"question": question, "page": "https://cafe.test/menu"} | ({"chat_id": chat_id} if chat_id else {})
    r = client.post(f"/api/public/{slug}/ask", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _poll(client, slug, chat_id, key, after=0):
    return client.get(f"/api/public/{slug}/chats/{chat_id}?after={after}", headers={"X-Chat-Key": key})


def test_a_visitor_conversation_is_one_chat(client):
    boss, h, slug = _biz(client, "Chat Cafe", "boss@chatcafe.com")
    first = _ask(client, slug, "What are your opening hours?")
    cid, key = first["chat_id"], first["chat_key"]
    assert first["handoff"] is False and "9am" in first["answer"] and first["message_id"]

    second = _ask(client, slug, "Are you open Saturday?", cid, key)
    assert second["chat_id"] == cid and "chat_key" not in second  # same conversation
    assert _ask(client, slug, "hello", cid, "wrong-key")["chat_id"] != cid  # someone else can't join it
    assert _ask(client, slug, "hello")["chat_id"] != cid

    with session.SessionLocal() as db:  # AI answers are still saved as tickets, linked to the chat
        assert db.query(Ticket).filter_by(chat_id=cid).count() == 2

    listed = client.get("/api/chats", headers=h).json()
    mine = next(c for c in listed if c["id"] == cid)
    assert mine["status"] == "ai" and mine["first_question"] == "What are your opening hours?"
    assert mine["page"] == "https://cafe.test/menu"
    full = client.get(f"/api/chats/{cid}", headers=h).json()
    assert [m["sender"] for m in full["messages"]] == ["visitor", "ai", "visitor", "ai"]


def test_team_joins_replies_hands_back_and_ends(client):
    boss, h, slug = _biz(client, "Live Salon", "boss@livesalon.com")
    agent, _ = _join(client, h, "sam@livesalon.com", "agent")
    a = agent["headers"]

    r = _ask(client, slug, "Can I talk to a person please?")
    cid, key = r["chat_id"], r["chat_key"]
    assert r["handoff"] is True
    p = client.get("/api/pulse", headers=h).json()
    assert p["waiting_chats"] == 1 and p["latest_waiting_chat"] == cid
    assert client.get("/api/chats", headers=a).json()[0]["id"] == cid  # waiting chats come first

    # The visitor's page is open: it checks in, so the team sees them as online.
    assert _poll(client, slug, cid, key).json()["status"] == "waiting"
    assert next(c for c in client.get("/api/chats", headers=a).json() if c["id"] == cid)["online"] is True

    # Sam (an agent) joins: AskOwl goes quiet and the visitor sees who joined.
    joined = client.post(f"/api/chats/{cid}/join", headers=a).json()
    assert joined["status"] == "human" and joined["agent"]["name"]
    seen = _poll(client, slug, cid, key, after=r["message_id"]).json()
    assert seen["status"] == "human" and seen["agent"]
    assert seen["messages"][-1]["sender"] == "system" and "joined the chat" in seen["messages"][-1]["text"]
    last = seen["messages"][-1]["id"]

    # Someone else on the team can't take over or reply.
    taken = client.post(f"/api/chats/{cid}/join", headers=h)
    assert taken.status_code == 400 and "already in this chat" in taken.json()["detail"]
    assert client.post(f"/api/chats/{cid}/reply", json={"text": "hi"}, headers=h).status_code == 400

    # Visitor writes: no AI answer, no ticket; it shows up for Sam.
    with session.SessionLocal() as db:
        tickets_before = db.query(Ticket).filter_by(chat_id=cid).count()
    w = _ask(client, slug, "I'd like to book a wedding package for 6 people", cid, key)
    assert w["human"] is True and w["answer"] is None
    with session.SessionLocal() as db:
        assert db.query(Ticket).filter_by(chat_id=cid).count() == tickets_before
    assert client.get(f"/api/chats/{cid}", headers=a).json()["messages"][-1]["text"].startswith("I'd like to book")

    # Sam replies; the visitor's widget picks it up (and never gets its own messages back).
    sent = client.post(f"/api/chats/{cid}/reply", json={"text": "Of course! Which date?"}, headers=a)
    assert sent.status_code == 201 and sent.json()["sender"] == "agent"
    got = _poll(client, slug, cid, key, after=last).json()["messages"]
    assert [m["sender"] for m in got] == ["agent"] and got[0]["text"] == "Of course! Which date?" and got[0]["name"]

    # Hand back to the AI: it answers again.
    client.post(f"/api/chats/{cid}/release", headers=a)
    assert _ask(client, slug, "What are your opening hours?", cid, key)["answer"]

    # End: the visitor sees it ended, and a new question starts a fresh chat.
    ended = client.post(f"/api/chats/{cid}/end", headers=a).json()
    assert ended["status"] == "closed"
    v = _poll(client, slug, cid, key).json()
    assert v["status"] == "closed" and "ended" in v["messages"][-1]["text"]
    assert client.post(f"/api/chats/{cid}/join", headers=a).status_code == 400
    assert _ask(client, slug, "One more question", cid, key)["chat_id"] != cid


def test_contact_details_and_privacy(client):
    boss, h, slug = _biz(client, "Private Spa", "boss@chat-privatespa.com")
    other = signup(client, "Other Spa", "boss@chat-otherspa.com")["headers"]
    r = _ask(client, slug, "I need to speak to a human")
    cid = r["chat_id"]
    client.post(
        f"/api/public/{slug}/tickets/{r['ticket_id']}/contact",
        json={"key": r["contact_key"], "name": "Ana", "contact": "ana@example.com"},
    )
    c = client.get(f"/api/chats/{cid}", headers=h).json()
    assert c["visitor_name"] == "Ana" and c["visitor_contact"] == "ana@example.com"

    assert client.get(f"/api/chats/{cid}", headers=other).status_code == 404
    assert client.post(f"/api/chats/{cid}/join", headers=other).status_code == 404
    assert all(x["id"] != cid for x in client.get("/api/chats", headers=other).json())
    assert _poll(client, slug, cid, "wrong-key").status_code == 404
    assert client.get(f"/api/public/{slug}/chats/{cid}").status_code == 404  # no key
    assert client.get("/api/chats").status_code == 401
