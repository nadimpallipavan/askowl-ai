"""Push notifications: our signing key, device subscriptions, and who gets which alert."""

import base64
import json

import pytest

from app.db import session
from app.db.models import PushSubscription
from app.services import push
from tests.conftest import signup
from tests.test_booking import _at, _day, _setup
from tests.test_team import _join

FCM = "https://fcm.googleapis.com/fcm/send/"


@pytest.fixture
def sent(monkeypatch):
    """Instead of real push services: record what would be sent; answer with chosen statuses."""
    out = {"calls": [], "status": 201}
    monkeypatch.setattr(push, "INLINE", True)
    push.per_org.clear()

    def fake_send(sub, data, pem):
        assert "PRIVATE KEY" in pem
        out["calls"].append({"endpoint": sub["endpoint"], **json.loads(data)})
        return out["status"]

    monkeypatch.setattr(push, "_send", fake_send)
    return out


def _sub(client, h, name, label="iPhone"):
    body = {"endpoint": FCM + name, "keys": {"p256dh": "B" + "x" * 86, "auth": "auth-" + name}, "label": label}
    r = client.post("/api/push/subscribe", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_key_and_devices(client):
    h = signup(client, "Push Bakery", "boss@pushbakery.com")["headers"]
    k1 = client.get("/api/push/key", headers=h).json()["public_key"]
    assert k1 == client.get("/api/push/key", headers=h).json()["public_key"]  # made once, kept
    raw = base64.urlsafe_b64decode(k1 + "=" * (-len(k1) % 4))
    assert len(raw) == 65 and raw[0] == 4  # an uncompressed P-256 public key, as browsers expect

    for bad in ("http://fcm.googleapis.com/x", "https://evil.example.com/push", "https://127.0.0.1/x"):
        r = client.post(
            "/api/push/subscribe", json={"endpoint": bad, "keys": {"p256dh": "B" * 87, "auth": "a" * 22}}, headers=h
        )
        assert r.status_code == 400, bad
    apple = {
        "endpoint": "https://web.push.apple.com/QGa",
        "keys": {"p256dh": "B" * 87, "auth": "a" * 22},
        "label": "iPhone",
    }
    assert client.post("/api/push/subscribe", json=apple, headers=h).status_code == 201
    sid = _sub(client, h, "laptop", "Chrome on Mac")
    _sub(client, h, "laptop", "Chrome on Mac")  # the same browser again: updated, not duplicated
    devices = client.get("/api/push/devices", headers=h).json()
    assert [d["label"] for d in devices] == ["iPhone", "Chrome on Mac"]
    assert client.post("/api/push/unsubscribe", json={"id": sid}, headers=h).json()["removed"] is True
    assert len(client.get("/api/push/devices", headers=h).json()) == 1
    assert client.get("/api/push/key").status_code == 401


def test_who_gets_which_alert(client, sent):
    boss, h, slug, sid = _setup(client, "Push Dental", "boss@pushdental.com")
    agent, _ = _join(client, h, "sam@pushdental.com", "agent")
    quiet, _ = _join(client, h, "kim@pushdental.com", "agent")
    client.patch("/api/auth/me", json={"notify_handoffs": False}, headers=quiet["headers"])
    other = signup(client, "Push Other", "boss@pushother.com")["headers"]
    _sub(client, h, "boss-phone")
    _sub(client, agent["headers"], "sam-phone")
    _sub(client, quiet["headers"], "kim-phone")
    _sub(client, other, "other-phone")

    # A website visitor asks for a person: everyone who wants handoff alerts, in this business only.
    r = client.post(f"/api/public/{slug}/ask", json={"question": "Can I talk to a person please?"}).json()
    got = {c["endpoint"].rsplit("/", 1)[1]: c for c in sent["calls"]}
    assert set(got) == {"boss-phone", "sam-phone"}
    assert got["sam-phone"]["title"] == "A website visitor needs a person"
    assert got["sam-phone"]["body"] == "Can I talk to a person please?" and got["sam-phone"]["url"] == "/app/#chats"

    # Sam joins the chat: the visitor's next messages go to Sam only.
    sent["calls"].clear()
    client.post(f"/api/chats/{r['chat_id']}/join", headers=agent["headers"])
    client.post(
        f"/api/public/{slug}/ask",
        json={"question": "It's about my crown", "chat_id": r["chat_id"]},
        headers={"X-Chat-Key": r["chat_key"]},
    )
    assert [c["endpoint"].rsplit("/", 1)[1] for c in sent["calls"]] == ["sam-phone"]
    assert sent["calls"][0]["body"] == "It's about my crown" and sent["calls"][0]["tag"] == f"chat-{r['chat_id']}"

    # A booking: everyone on the team with notifications on.
    sent["calls"].clear()
    client.post(
        f"/api/public/{slug}/appointments",
        json={"service_id": sid, "start": _at(_day(), 10), "name": "Ana Diaz", "contact": "ana@example.com"},
    )
    assert {c["endpoint"].rsplit("/", 1)[1] for c in sent["calls"]} == {"boss-phone", "sam-phone", "kim-phone"}
    assert sent["calls"][0]["title"] == "New booking" and "Ana Diaz" in sent["calls"][0]["body"]

    # Practice questions in "Try it" never alert anyone.
    sent["calls"].clear()
    client.post("/api/ask", json={"question": "Can I speak to a human?"}, headers=h)
    assert sent["calls"] == []


def test_removed_devices_are_cleaned_up_and_test_button(client, sent):
    h = signup(client, "Push Cafe", "boss@pushcafe.com")["headers"]
    assert client.post("/api/push/test", headers=h).status_code == 400  # nothing to send to yet
    _sub(client, h, "old-phone")
    r = client.post("/api/push/test", headers=h)
    assert r.status_code == 200 and sent["calls"][-1]["title"] == "AskOwl notifications are on"
    sent["status"] = 410  # the phone removed the app: the push service says it's gone
    client.post("/api/push/test", headers=h)
    with session.SessionLocal() as db:
        assert db.query(PushSubscription).filter(PushSubscription.endpoint == FCM + "old-phone").count() == 0
