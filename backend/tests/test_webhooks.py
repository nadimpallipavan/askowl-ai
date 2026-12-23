"""Webhooks: safe addresses, signed events for handoffs and bookings, retries, pausing, Slack format."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.core import config
from app.services import webhooks
from tests.conftest import signup
from tests.test_booking import _at, _day, _setup
from tests.test_team import _join

HOURS_DOC = {"files": ("hours.md", b"# Opening hours\nWe are open 9am to 5pm, Monday to Saturday.", "text/markdown")}


class Receiver:
    """A tiny local web server that records what AskOwl sends and answers with chosen status codes."""

    def __init__(self):
        self.got: list[dict] = []
        self.codes: list[int] = []  # answers to give, in order; then 200
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.got.append({"path": self.path, "headers": dict(self.headers), "body": body})
                code = outer.codes.pop(0) if outer.codes else 200
                self.send_response(code)
                if code == 302:
                    self.send_header("Location", "http://127.0.0.1:1/elsewhere")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"

    def events(self) -> list[dict]:
        return [json.loads(g["body"]) for g in self.got]


@pytest.fixture
def rx(monkeypatch):
    monkeypatch.setattr(config, "WEBHOOK_ALLOW_PRIVATE", True)
    monkeypatch.setattr(webhooks, "INLINE", True)
    monkeypatch.setattr(webhooks, "RETRY_DELAYS", (0, 0, 0))
    webhooks.events_per_org.clear()
    r = Receiver()
    yield r
    r.server.shutdown()


def _hook(client, h, url, events, **extra):
    r = client.post("/api/webhooks", json={"url": url, "events": events} | extra, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_address_rules(client, monkeypatch):
    monkeypatch.setattr(config, "WEBHOOK_ALLOW_PRIVATE", False)
    h = signup(client, "Hook Rules", "boss@hookrules.com")["headers"]
    add = lambda url: client.post("/api/webhooks", json={"url": url, "events": ["handoff.created"]}, headers=h)  # noqa: E731
    assert "https://" in add("http://example.com/hook").json()["detail"]  # https only
    assert "private" in add("https://127.0.0.1/hook").json()["detail"]
    assert "private" in add("https://10.0.0.5/hook").json()["detail"]
    assert "private" in add("https://169.254.169.254/latest").json()["detail"]  # cloud metadata
    assert "found" in add("https://no-such-host.invalid/hook").json()["detail"]
    bad_event = client.post("/api/webhooks", json={"url": "https://1.1.1.1/x", "events": ["nope"]}, headers=h)
    assert bad_event.status_code == 400 and "event" in bad_event.json()["detail"]
    assert webhooks.style("https://hooks.slack.com/services/T0/B0/xyz") == "slack"
    assert webhooks.style("https://discord.com/api/webhooks/1/abc") == "discord"
    assert webhooks.style("https://hooks.zapier.com/hooks/catch/1/abc/") == "json"


def test_roles_limits_and_other_businesses(client, rx):
    boss = signup(client, "Hook Team", "boss@hookteam.com")
    h = boss["headers"]
    agent, _ = _join(client, h, "agent@hookteam.com", "agent")
    assert client.get("/api/webhooks", headers=agent["headers"]).status_code == 403
    assert (
        client.post(
            "/api/webhooks", json={"url": rx.url, "events": ["handoff.created"]}, headers=agent["headers"]
        ).status_code
        == 403
    )

    hooks = [_hook(client, h, rx.url, ["handoff.created"]) for _ in range(config.WEBHOOKS_PER_BUSINESS)]
    over = client.post("/api/webhooks", json={"url": rx.url, "events": ["handoff.created"]}, headers=h)
    assert over.status_code == 400 and "up to" in over.json()["detail"]
    listed = client.get("/api/webhooks", headers=h).json()
    assert len(listed["webhooks"]) == config.WEBHOOKS_PER_BUSINESS and len(listed["events"]) == 7
    assert listed["webhooks"][0]["secret"].startswith("whsec_")

    other = signup(client, "Hook Other", "boss@hookother.com")["headers"]
    hid = hooks[0]["id"]
    assert client.patch(f"/api/webhooks/{hid}", json={"active": False}, headers=other).status_code == 404
    assert client.post(f"/api/webhooks/{hid}/test", headers=other).status_code == 404
    assert client.delete(f"/api/webhooks/{hid}", headers=other).status_code == 404
    assert client.delete(f"/api/webhooks/{hid}", headers=h).status_code == 204
    assert len(client.get("/api/webhooks", headers=h).json()["webhooks"]) == config.WEBHOOKS_PER_BUSINESS - 1


def test_handoff_events_are_signed_and_complete(client, rx):
    boss = signup(client, "Hook Cafe", "boss@hookcafe.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    client.post("/api/documents", files=HOURS_DOC, headers=h)
    hook = _hook(client, h, rx.url, ["handoff.created", "handoff.updated"], description="Zapier")
    _hook(client, h, rx.url + "?only=bookings", ["appointment.booked"])  # must not get handoffs

    assert (
        client.post(f"/api/public/{slug}/ask", json={"question": "What are your opening hours?"}).json()["handoff"]
        is False
    )
    assert rx.got == []  # answered questions send nothing

    r = client.post(f"/api/public/{slug}/ask", json={"question": "I want to talk to a person please"}).json()
    assert len(rx.got) == 1
    sent = rx.got[0]
    assert sent["path"] == "/hook" and sent["headers"]["X-AskOwl-Event"] == "handoff.created"
    assert webhooks.verify(hook["secret"], sent["body"], sent["headers"]["X-AskOwl-Signature"])
    assert not webhooks.verify(hook["secret"], sent["body"] + b" ", sent["headers"]["X-AskOwl-Signature"])
    assert not webhooks.verify("whsec_wrong", sent["body"], sent["headers"]["X-AskOwl-Signature"])
    e = rx.events()[0]
    assert e["event"] == "handoff.created" and e["business"]["slug"] == slug
    assert e["data"]["id"] == r["ticket_id"] and e["data"]["question"] == "I want to talk to a person please"
    assert e["data"]["change"] == "created" and e["data"]["link"].endswith("/app/#tickets")
    assert "needs a person" in e["summary"] and "sources" not in e["data"]
    assert sent["headers"]["X-AskOwl-Delivery"] == e["id"]

    url = f"/api/public/{slug}/tickets/{r['ticket_id']}/contact"
    client.post(url, json={"key": r["contact_key"], "name": "Ana", "contact": "ana@example.com"})
    tid = r["ticket_id"]
    client.post(f"/api/tickets/{tid}/assign", json={"user_id": boss["user"]["id"]}, headers=h)
    client.patch(f"/api/tickets/{tid}", json={"status": "closed", "note": "Called her back"}, headers=h)
    changes = [(x["event"], x["data"]["change"]) for x in rx.events()[1:]]
    assert changes == [("handoff.updated", "contact"), ("handoff.updated", "assigned"), ("handoff.updated", "closed")]
    last = rx.events()[-1]["data"]
    assert last["contact"] == "ana@example.com" and last["status"] == "closed" and last["by"]

    # Playground questions are practice: no events.
    before = len(rx.got)
    client.post("/api/ask", json={"question": "Can I speak to a human?"}, headers=h)
    assert len(rx.got) == before

    deliveries = client.get(f"/api/webhooks/{hook['id']}/deliveries", headers=h).json()
    assert len(deliveries) == 4 and all(d["ok"] and d["status_code"] == 200 for d in deliveries)


def test_booking_events(client, rx):
    boss, h, slug, sid = _setup(client, "Hook Dental", "boss@hookdental.com")
    _hook(client, h, rx.url, ["appointment.booked", "appointment.cancelled"])
    d = _day()
    person = {"service_id": sid, "start": _at(d, 10), "name": "Ana Diaz", "contact": "ana@example.com"}
    appt = client.post(f"/api/public/{slug}/appointments", json=person).json()
    client.post(f"/api/appointments/{appt['id']}/cancel", headers=h)
    client.post(f"/api/appointments/{appt['id']}/cancel", headers=h)  # already cancelled: no second event
    ev = rx.events()
    assert [e["event"] for e in ev] == ["appointment.booked", "appointment.cancelled"]
    data = ev[0]["data"]
    assert (
        data["service"] == "Cleaning" and data["customer_name"] == "Ana Diaz" and data["timezone"] == "America/New_York"
    )
    assert "10:00 AM" in data["when_local"] and data["start"].startswith(str(d))
    assert "Appointment booked: Cleaning for Ana Diaz" in ev[0]["summary"]


def test_retries_failures_and_pausing(client, rx, monkeypatch):
    boss = signup(client, "Hook Retry", "boss@hookretry.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    hook = _hook(client, h, rx.url, ["handoff.created"])
    ask = lambda: client.post(f"/api/public/{slug}/ask", json={"question": "I need a human please"})  # noqa: E731

    rx.codes = [500, 503]  # fails twice, then works
    ask()
    d = client.get(f"/api/webhooks/{hook['id']}/deliveries", headers=h).json()[0]
    assert d["ok"] and d["attempts"] == 3 and len(rx.got) == 3
    assert len({g["headers"]["X-AskOwl-Delivery"] for g in rx.got}) == 1  # same delivery id on retries

    rx.codes = [400]  # the receiver rejects it: not retried
    ask()
    d = client.get(f"/api/webhooks/{hook['id']}/deliveries", headers=h).json()[0]
    assert not d["ok"] and d["attempts"] == 1 and d["status_code"] == 400 and "400" in d["error"]

    rx.codes = [302]  # redirects aren't followed
    ask()
    d = client.get(f"/api/webhooks/{hook['id']}/deliveries", headers=h).json()[0]
    assert not d["ok"] and "redirect" in d["error"]

    monkeypatch.setattr(config, "WEBHOOK_DISABLE_AFTER", 3)
    rx.codes = [500] * 3
    ask()  # third failure in a row → paused
    state = client.get("/api/webhooks", headers=h).json()["webhooks"][0]
    assert state["active"] is False and "Paused after 3" in state["disabled_reason"]
    n = len(rx.got)
    ask()
    assert len(rx.got) == n  # paused: nothing sent
    on = client.patch(f"/api/webhooks/{hook['id']}", json={"active": True}, headers=h).json()
    assert on["active"] and on["disabled_reason"] == ""
    ask()
    assert len(rx.got) == n + 1


def test_test_button_secret_and_slack_format(client, rx):
    boss = signup(client, "Hook Test", "boss@hooktest.com")
    h = boss["headers"]
    hook = _hook(client, h, rx.url, ["handoff.created"])
    r = client.post(f"/api/webhooks/{hook['id']}/test", headers=h).json()
    assert r["ok"] and r["event"] == "test" and r["status_code"] == 200
    sent = rx.events()[0]
    assert sent["event"] == "test" and "your webhook works" in sent["summary"]

    rx.codes = [404]
    bad = client.post(f"/api/webhooks/{hook['id']}/test", headers=h).json()
    assert not bad["ok"] and bad["status_code"] == 404
    state = client.get("/api/webhooks", headers=h).json()["webhooks"][0]
    assert state["active"] and state["last"]["status_code"] == 404  # tests never pause a webhook

    renewed = client.post(f"/api/webhooks/{hook['id']}/secret", headers=h).json()
    assert renewed["secret"] != hook["secret"] and renewed["secret"].startswith("whsec_")

    p = webhooks.payload(
        type("O", (), {"id": 1, "name": "Cafe", "slug": "cafe"})(),
        "handoff.created",
        {"id": 7, "question": "Open Sunday?", "link": "https://x/app/#tickets"},
    )
    slack = json.loads(webhooks.body_for("https://hooks.slack.com/services/T/B/x", p))
    assert list(slack) == ["text"] and "*Cafe*" in slack["text"] and "Open Sunday?" in slack["text"]
    discord = json.loads(webhooks.body_for("https://discord.com/api/webhooks/1/abc", p))
    assert list(discord) == ["content"] and "https://x/app/#tickets" in discord["content"]


def test_changing_a_webhook(client, rx, monkeypatch):
    h = signup(client, "Hook Edit", "boss@hookedit.com")["headers"]
    hook = _hook(client, h, rx.url, ["handoff.created"])
    r = client.patch(
        f"/api/webhooks/{hook['id']}",
        json={"events": ["appointment.booked"], "description": " Slack  #front "},
        headers=h,
    )
    assert r.json()["events"] == ["appointment.booked"] and r.json()["description"] == "Slack #front"
    monkeypatch.setattr(config, "WEBHOOK_ALLOW_PRIVATE", False)
    bad = client.patch(f"/api/webhooks/{hook['id']}", json={"url": "https://192.168.1.10/x"}, headers=h)
    assert bad.status_code == 400 and "private" in bad.json()["detail"]
