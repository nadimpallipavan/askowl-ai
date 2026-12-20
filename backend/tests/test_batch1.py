"""Smoother live chat: saved replies, typing indicators, suggested replies, ratings and the transcript email."""

import pytest

from app.services import notifications
from tests.conftest import signup
from tests.test_routing import _offline, _online
from tests.test_team import _join

HOURS_DOC = {"files": ("hours.md", b"# Opening hours\nWe are open 9am to 5pm, Monday to Saturday.", "text/markdown")}


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(notifications, "dispatch", lambda ticket_id: None)
    monkeypatch.setattr(notifications, "dispatch_customer_ack", lambda ticket_id: None)


def _ask(client, slug, q, cid=None, key=""):
    body = {"question": q} | ({"chat_id": cid} if cid else {})
    return client.post(f"/api/public/{slug}/ask", json=body, headers={"X-Chat-Key": key} if key else {}).json()


def _poll(client, slug, cid, key):
    return client.get(f"/api/public/{slug}/chats/{cid}?after=0", headers={"X-Chat-Key": key}).json()


def test_saved_replies(client):
    boss = signup(client, "Saved Salon", "boss@savedsalon.com")
    h = boss["headers"]
    sam, _ = _join(client, h, "sam@savedsalon.com", "agent", "Sam")
    starters = client.get("/api/saved-replies", headers=sam["headers"]).json()
    assert {r["shortcut"] for r in starters} >= {"hello", "thanks"}  # a few to start with

    r = client.post(
        "/api/saved-replies",
        json={"shortcut": "/Opening Hours", "title": "Hours", "body": "Hi {name}, we're open 9 to 5."},
        headers=h,
    )
    assert r.status_code == 201 and r.json()["shortcut"] == "opening-hours"
    rid = r.json()["id"]
    assert (
        client.post("/api/saved-replies", json={"shortcut": "opening-hours", "body": "again"}, headers=h).status_code
        == 400
    )
    assert (
        client.post("/api/saved-replies", json={"shortcut": "x", "body": "y"}, headers=sam["headers"]).status_code
        == 403
    )
    r = client.put(
        f"/api/saved-replies/{rid}", json={"shortcut": "hours", "title": "Hours", "body": "Open 9 to 5."}, headers=h
    )
    assert r.json()["shortcut"] == "hours"
    other = signup(client, "Other Saved", "boss@othersaved.com")["headers"]
    assert client.delete(f"/api/saved-replies/{rid}", headers=other).status_code == 404
    assert client.delete(f"/api/saved-replies/{rid}", headers=h).status_code == 204
    assert all(x["id"] != rid for x in client.get("/api/saved-replies", headers=h).json())


def test_typing_both_ways(client, quiet):
    boss = signup(client, "Typing Cafe", "boss@typingcafe.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    r = _ask(client, slug, "I want to talk to a person please")
    cid, key = r["chat_id"], r["chat_key"]
    assert client.post(f"/api/chats/{cid}/typing", headers=h).status_code == 400  # join first
    client.post(f"/api/chats/{cid}/join", headers=h)

    assert _poll(client, slug, cid, key)["agent_typing"] is False
    assert client.post(f"/api/chats/{cid}/typing", headers=h).status_code == 204
    assert _poll(client, slug, cid, key)["agent_typing"] is True

    assert client.get(f"/api/chats/{cid}", headers=h).json()["visitor_typing"] is False
    assert client.post(f"/api/public/{slug}/chats/{cid}/typing", headers={"X-Chat-Key": key}).status_code == 204
    assert client.get(f"/api/chats/{cid}", headers=h).json()["visitor_typing"] is True
    assert client.post(f"/api/public/{slug}/chats/{cid}/typing", headers={"X-Chat-Key": "wrong"}).status_code == 404


def test_rating_after_a_person_helped(client, quiet):
    boss = signup(client, "Rate Spa", "boss@ratespa.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    _offline(h, client)
    sam, _ = _join(client, h, "sam@ratespa.com", "agent", "Sam")
    _online(client, sam["headers"])
    r = _ask(client, slug, "I want to talk to a person please")
    cid, key = r["chat_id"], r["chat_key"]
    rate = f"/api/public/{slug}/chats/{cid}/rate"
    assert client.post(rate, json={"rating": 1}, headers={"X-Chat-Key": key}).status_code == 400  # not ended yet

    client.post(f"/api/chats/{cid}/join", headers=sam["headers"])
    client.post(f"/api/chats/{cid}/reply", json={"text": "Hi, Sam here!"}, headers=sam["headers"])
    client.post(f"/api/inbox/chat:{cid}/done", json={}, headers=sam["headers"])
    assert _poll(client, slug, cid, key)["can_rate"] is True

    assert client.post(rate, json={"rating": 0}, headers={"X-Chat-Key": key}).status_code == 422
    ok = client.post(rate, json={"rating": -1, "comment": "  Took   a while "}, headers={"X-Chat-Key": key})
    assert ok.status_code == 200
    assert client.post(rate, json={"rating": 1}, headers={"X-Chat-Key": key}).status_code == 400  # once only
    assert _poll(client, slug, cid, key)["can_rate"] is False

    d = client.get(f"/api/inbox/chat:{cid}", headers=h).json()
    assert d["chat"]["rating"] == {"value": -1, "comment": "Took a while"}
    team = {p["name"]: p for p in client.get("/api/inbox/team", headers=h).json()["people"]}
    assert team["Sam"]["ratings"] == 1 and team["Sam"]["happy_percent"] == 0

    # A chat only AskOwl answered can't be rated.
    r2 = _ask(client, slug, "hello")
    assert _poll(client, slug, r2["chat_id"], r2["chat_key"])["can_rate"] is False


def test_transcript_email_when_the_chat_ends(client, mail, quiet, monkeypatch):
    monkeypatch.setattr(notifications, "dispatch_transcript", notifications.send_transcript)
    boss = signup(client, "Transcript Deli", "boss@transcriptdeli.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    r = _ask(client, slug, "I want to talk to a person please")
    cid = r["chat_id"]
    client.post(
        f"/api/public/{slug}/tickets/{r['ticket_id']}/contact",
        json={"key": r["contact_key"], "contact": "ana@example.com"},
    )
    client.post(f"/api/chats/{cid}/join", headers=h)
    client.post(f"/api/chats/{cid}/reply", json={"text": "Your order ships tomorrow."}, headers=h)
    mail.sent.clear()
    client.post(f"/api/chats/{cid}/end", headers=h)
    (m,) = mail.sent
    assert m["To"] == "ana@example.com" and "Transcript Deli" in m["Subject"] and "Transcript Deli" in m["From"]
    text = m.get_body(("plain",)).get_content()
    assert "I want to talk to a person" in text and "Your order ships tomorrow." in text
    assert "joined the chat" not in text  # system notes stay out


def test_suggested_reply_from_documents(client, quiet):
    boss = signup(client, "Suggest Bakery", "boss@suggestbakery.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    client.post("/api/documents", files=HOURS_DOC, headers=h)
    r = _ask(client, slug, "I want to talk to a person please")
    cid, key = r["chat_id"], r["chat_key"]
    client.post(f"/api/chats/{cid}/join", headers=h)
    _ask(client, slug, "What are your opening hours?", cid, key)  # goes to the person, not AskOwl
    s = client.post(f"/api/inbox/chat:{cid}/suggest", headers=h).json()
    assert "9am" in s["text"] and "documents" in s["note"]
    # Nothing was sent to the customer.
    assert all("9am" not in m["text"] for m in _poll(client, slug, cid, key)["messages"] if m["sender"] != "visitor")

    r = _ask(client, slug, "Can a person tell me about the moon landing?")
    s = client.post(f"/api/inbox/chat:{r['chat_id']}/suggest", headers=h).json()
    assert s["text"] == "" and "don't answer" in s["note"]
