"""Late replies: when someone has a customer but doesn't answer in time, the owner finds out and (by default)
the customer goes to someone else who is free."""

from datetime import UTC, datetime, timedelta

import pytest

from app.db import session
from app.db.models import Chat, ChatMessage, Ticket, User
from app.services import notifications, routing
from tests.conftest import signup
from tests.test_routing import _offline, _online
from tests.test_team import _join


@pytest.fixture
def alerts(monkeypatch, mail):
    monkeypatch.setattr(notifications, "dispatch", lambda ticket_id: None)
    monkeypatch.setattr(notifications, "dispatch_customer_ack", lambda ticket_id: None)
    monkeypatch.setattr(
        notifications,
        "dispatch_owner_alert",
        lambda org_id, ids, t, b: notifications.send_owner_alert(org_id, ids, t, b),
    )
    routing.owner_alerts_per_org = None
    return mail


def _team(client, name):
    slug_name = name.lower().replace(" ", "")
    boss = signup(client, name, f"boss@{slug_name}.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    _offline(h, client)
    sam, _ = _join(client, h, f"sam@{slug_name}.com", "agent", "Sam")
    kim, _ = _join(client, h, f"kim@{slug_name}.com", "agent", "Kim")
    r = client.put("/api/inbox/rules", json={"live_minutes": 2, "later_minutes": 30, "action": "move"}, headers=h)
    assert r.status_code == 200, r.text
    return h, slug, sam["headers"], kim["headers"]


def _ask(client, slug):
    return client.post(f"/api/public/{slug}/ask", json={"question": "I want to talk to a person please"}).json()


def _age_assignment(chat_id, minutes):
    with session.SessionLocal() as db:
        for t in db.query(Ticket).filter_by(chat_id=chat_id):
            t.assigned_at = datetime.now(UTC) - timedelta(minutes=minutes)
            t.created_at = datetime.now(UTC) - timedelta(minutes=minutes)
        db.commit()


def _check():
    with session.SessionLocal() as db:
        return routing.check_late(db)


def _handler(client, h, chat_id):
    item = next(i for i in client.get("/api/inbox", headers=h).json() if i["ref"] == f"chat:{chat_id}")
    return item


def test_no_reply_moves_the_customer_and_tells_the_owner(client, alerts):
    h, slug, sh, kh = _team(client, "Late Dental")
    _online(client, sh)
    r = _ask(client, slug)
    assert _handler(client, h, r["chat_id"])["handler"]["name"] == "Sam"  # Sam was the only one online
    _online(client, kh)

    _age_assignment(r["chat_id"], 3)  # Sam has had them 3 minutes (limit 2) and said nothing
    item = _handler(client, h, r["chat_id"])
    assert item["late"]["kind"] == "no_reply" and item["late"]["minutes"] >= 3
    assert client.get("/api/inbox/counts", headers=h).json()["late"] == 1

    alerts.sent.clear()
    assert _check() == 1
    item = _handler(client, h, r["chat_id"])
    assert item["handler"]["name"] == "Kim" and item["late"] is None  # a fresh deadline for Kim
    team = {p["name"]: p for p in client.get("/api/inbox/team", headers=h).json()["people"]}
    assert team["Sam"]["status"] == "away"  # he wasn't at the desk
    msgs = client.get(f"/api/public/{slug}/chats/{r['chat_id']}?after=0", headers={"X-Chat-Key": r["chat_key"]}).json()
    assert msgs["messages"][-1]["text"].startswith("Kim from our team")
    (mail,) = alerts.sent
    assert mail["To"] == "boss@latedental.com" and "Sam didn't reply" in mail["Subject"] and "Kim" in mail["Subject"]
    d = client.get(f"/api/inbox/chat:{r['chat_id']}", headers=h).json()
    assert any("Moved from Sam" in (e["body"] or "") for e in d["tickets"][0]["events"])

    assert _check() == 0  # handled once, not every minute


def test_alert_only_keeps_the_customer_with_them(client, alerts):
    h, slug, sh, kh = _team(client, "Alert Salon")
    client.put("/api/inbox/rules", json={"live_minutes": 2, "later_minutes": 30, "action": "alert"}, headers=h)
    _online(client, sh)
    r = _ask(client, slug)
    _age_assignment(r["chat_id"], 3)
    alerts.sent.clear()
    assert _check() == 1
    assert _handler(client, h, r["chat_id"])["handler"]["name"] == "Sam"
    assert [m["To"] for m in alerts.sent] == ["boss@alertsalon.com"]
    team = {p["name"]: p for p in client.get("/api/inbox/team", headers=h).json()["people"]}
    assert team["Sam"]["status"] == "available" and team["Sam"]["late_now"] == 1


def test_customer_waiting_in_a_chat_and_reply_times(client, alerts):
    h, slug, sh, _kh = _team(client, "Waiting Cafe")
    _online(client, sh)
    r = _ask(client, slug)
    cid, key = r["chat_id"], r["chat_key"]
    client.post(f"/api/chats/{cid}/join", headers=sh)
    assert _handler(client, h, cid)["late"] is None  # joining is responding
    team = {p["name"]: p for p in client.get("/api/inbox/team", headers=h).json()["people"]}
    assert team["Sam"]["first_reply_seconds"] is not None

    # The customer writes and Sam doesn't answer for 3 minutes.
    client.post(
        f"/api/public/{slug}/ask",
        json={"question": "Hello? Are you there?", "chat_id": cid},
        headers={"X-Chat-Key": key},
    )
    with session.SessionLocal() as db:
        m = db.query(ChatMessage).filter_by(chat_id=cid, sender="visitor").order_by(ChatMessage.id.desc()).first()
        m.created_at = datetime.now(UTC) - timedelta(minutes=3)
        db.commit()
    assert _handler(client, h, cid)["late"]["kind"] == "customer_waiting"
    alerts.sent.clear()
    assert _check() == 1 and _check() == 0
    assert "waited" in alerts.sent[0]["Subject"] and "Sam" in alerts.sent[0]["Subject"]

    # Sam answers: no longer late.
    client.post(f"/api/chats/{cid}/reply", json={"text": "Sorry! I'm here."}, headers=sh)
    assert _handler(client, h, cid)["late"] is None


def test_nobody_free_tells_the_owner(client, alerts):
    h, slug, _sh, _kh = _team(client, "Empty Deli")
    r = _ask(client, slug)  # nobody online
    with session.SessionLocal() as db:
        db.get(Chat, r["chat_id"]).visitor_seen_at = datetime.now(UTC) - timedelta(minutes=10)  # they left
        for t in db.query(Ticket).filter_by(chat_id=r["chat_id"]):
            t.created_at = datetime.now(UTC) - timedelta(minutes=31)  # past the 30-minute "later" limit
        db.commit()
    assert _handler(client, h, r["chat_id"])["late"]["kind"] == "nobody_free"
    alerts.sent.clear()
    assert _check() == 1
    assert "nobody on the team was free" in alerts.sent[0]["Subject"]


def test_rules_are_for_owners_and_checked(client, alerts):
    h, _slug, sh, _kh = _team(client, "Deadline Bakery")
    assert (
        client.put(
            "/api/inbox/rules", json={"live_minutes": 5, "later_minutes": 60, "action": "move"}, headers=sh
        ).status_code
        == 403
    )
    assert (
        client.put(
            "/api/inbox/rules", json={"live_minutes": 0, "later_minutes": 60, "action": "move"}, headers=h
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/inbox/rules", json={"live_minutes": 5, "later_minutes": 60, "action": "fire"}, headers=h
        ).status_code
        == 422
    )
    t = client.get("/api/inbox/team", headers=h).json()
    assert t["rules"] == {"live_minutes": 2, "later_minutes": 30, "action": "move"}
    with session.SessionLocal() as db:
        assert db.query(User).count() > 0
