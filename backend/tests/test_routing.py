"""Automatic routing: customers who ask for a person go to someone free, or wait and go to the next free person."""

import pytest

from app.services import notifications
from tests.conftest import signup
from tests.test_team import _join


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(notifications, "dispatch", lambda ticket_id: None)
    monkeypatch.setattr(notifications, "dispatch_customer_ack", lambda ticket_id: None)


def _online(client, headers):
    """The dashboard checking in (every few seconds in real life)."""
    from datetime import UTC, datetime, timedelta

    from app.db import session
    from app.db.models import User

    me = client.get("/api/auth/me", headers=headers).json()["user"]["id"]
    with session.SessionLocal() as db:  # force the next check-in to be written
        db.get(User, me).last_seen_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()
    assert client.get("/api/pulse", headers=headers).status_code == 200


def _offline(headers, client):
    from app.db import session
    from app.db.models import User

    me = client.get("/api/auth/me", headers=headers).json()["user"]["id"]
    with session.SessionLocal() as db:
        db.get(User, me).last_seen_at = None
        db.commit()


def _ask(client, slug, q="I want to talk to a person please"):
    return client.post(f"/api/public/{slug}/ask", json={"question": q}).json()


def _messages(client, slug, r):
    got = client.get(f"/api/public/{slug}/chats/{r['chat_id']}?after=0", headers={"X-Chat-Key": r["chat_key"]})
    return [m["text"] for m in got.json()["messages"]]


def test_goes_to_the_least_busy_available_person(client, quiet):
    boss = signup(client, "Route Dental", "boss@routedental.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    _offline(h, client)  # the owner isn't at the dashboard
    sam, _ = _join(client, h, "sam@routedental.com", "agent", "Sam Lee")
    kim, _ = _join(client, h, "kim@routedental.com", "agent", "Kim Park")
    _online(client, sam["headers"])
    _online(client, kim["headers"])

    first = _ask(client, slug)
    second = _ask(client, slug)
    team = {p["name"]: p for p in client.get("/api/inbox/team", headers=h).json()["people"]}
    assert team["Sam Lee"]["handling"] == 1 and team["Kim Park"]["handling"] == 1  # shared out, not piled on one

    # The customer is told who is coming.
    note = first["routing"]
    assert note.startswith(("Sam from our team", "Kim from our team"))
    assert note in _messages(client, slug, first)

    # A second question in the same chat stays with the same person.
    item = client.get("/api/inbox", headers=h).json()
    owner_of_first = next(i for i in item if i["ref"] == f"chat:{first['chat_id']}")["handler"]["name"]
    client.post(
        f"/api/public/{slug}/ask",
        json={"question": "Also, can a person tell me about payment plans?", "chat_id": first["chat_id"]},
        headers={"X-Chat-Key": first["chat_key"]},
    )
    again = next(i for i in client.get("/api/inbox", headers=h).json() if i["ref"] == f"chat:{first['chat_id']}")
    assert again["handler"]["name"] == owner_of_first and again["questions"] == 2
    assert second["chat_id"] != first["chat_id"]


def test_nobody_free_waits_then_goes_to_the_next_free_person(client, quiet):
    boss = signup(client, "Queue Spa", "boss@queuespa.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    _offline(h, client)
    sam, _ = _join(client, h, "sam@queuespa.com", "agent", "Sam")
    sh = sam["headers"]
    assert client.put("/api/inbox/capacity", json={"capacity": 1}, headers=h).json() == {"capacity": 1}
    assert client.put("/api/inbox/capacity", json={"capacity": 1}, headers=sh).status_code == 403  # owners set it

    # Nobody online: the customer is asked for contact details and waits.
    r = _ask(client, slug)
    assert "leave your email or phone" in r["routing"].lower()
    assert client.get("/api/inbox", headers=h).json()[0]["handler"] is None

    # Sam opens the dashboard: the waiting customer is his straight away.
    _online(client, sh)
    assert client.get("/api/inbox?view=mine", headers=sh).json()[0]["ref"] == f"chat:{r['chat_id']}"

    # Sam is full (limit 1): the next customer waits.
    r2 = _ask(client, slug)
    assert "leave your email" in r2["routing"].lower()
    team = {p["name"]: p for p in client.get("/api/inbox/team", headers=h).json()["people"]}
    assert team["Sam"]["state"] == "busy" and team["Sam"]["handling"] == 1

    # Sam finishes the first one: the second comes to him automatically.
    client.post(f"/api/inbox/chat:{r['chat_id']}/done", json={}, headers=sh)
    mine = [i["ref"] for i in client.get("/api/inbox?view=mine", headers=sh).json()]
    assert mine == [f"chat:{r2['chat_id']}"]


def test_away_people_get_nobody_and_replies_are_counted(client, quiet):
    boss = signup(client, "Away Cafe", "boss@awaycafe.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    _offline(h, client)
    sam, _ = _join(client, h, "sam@awaycafe.com", "agent", "Sam")
    sh = sam["headers"]
    _online(client, sh)
    assert client.post("/api/inbox/status", json={"status": "away"}, headers=sh).json() == {"status": "away"}
    r = _ask(client, slug)
    assert "leave your email" in r["routing"].lower()
    team = {p["name"]: p for p in client.get("/api/inbox/team", headers=h).json()["people"]}
    assert team["Sam"]["state"] == "away"

    # Back to available: the waiting customer is given to Sam, who joins and replies.
    client.post("/api/inbox/status", json={"status": "available"}, headers=sh)
    assert [i["ref"] for i in client.get("/api/inbox?view=mine", headers=sh).json()] == [f"chat:{r['chat_id']}"]
    client.post(f"/api/chats/{r['chat_id']}/join", headers=sh)
    client.post(f"/api/chats/{r['chat_id']}/reply", json={"text": "Hi, I'm Sam!"}, headers=sh)
    team = {p["name"]: p for p in client.get("/api/inbox/team", headers=h).json()["people"]}
    assert team["Sam"]["replies_today"] == 1 and team["Sam"]["handling"] == 1
    assert client.post("/api/inbox/status", json={"status": "lunch"}, headers=sh).status_code == 422

    # The history says AskOwl gave it to Sam.
    d = client.get(f"/api/inbox/chat:{r['chat_id']}", headers=h).json()
    assigned = [e for e in d["tickets"][0]["events"] if e["kind"] == "assigned"]
    assert assigned[0]["author"] == "" and assigned[0]["body"] == "Sam"


def test_only_the_assigned_person_gets_the_alert(client, mail, monkeypatch):
    monkeypatch.setattr(notifications, "dispatch", notifications.send_handoff_alert)
    monkeypatch.setattr(notifications, "dispatch_customer_ack", lambda ticket_id: None)
    notifications.alerts_per_org.clear()
    boss = signup(client, "Alert Deli", "boss@alertdeli.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    _offline(h, client)
    sam, _ = _join(client, h, "sam@alertdeli.com", "agent", "Sam")
    _online(client, sam["headers"])
    mail.sent.clear()
    _ask(client, slug)
    assert [m["To"] for m in mail.sent] == ["sam@alertdeli.com"]
    assert "is yours" in mail.sent[0]["Subject"]

    # Nobody free: everyone who gets alerts is told.
    client.post("/api/inbox/status", json={"status": "away"}, headers=sam["headers"])
    mail.sent.clear()
    _ask(client, slug)
    assert sorted(m["To"] for m in mail.sent) == ["boss@alertdeli.com", "sam@alertdeli.com"]
