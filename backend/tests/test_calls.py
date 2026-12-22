"""Phone call transcripts, outcomes and summaries."""

import json

import pytest

from app.services import llm, webhooks
from tests.conftest import signup
from tests.test_webhooks import Receiver

HOURS = {"files": ("hours.md", b"# Opening hours\nWe are open 9am to 5pm, Monday to Saturday.", "text/markdown")}


def _biz(client, name, email, number=""):
    boss = signup(client, name, email)
    h, slug = boss["headers"], boss["org"]["slug"]
    client.post("/api/documents", files=HOURS, headers=h)
    if number:
        client.patch("/api/settings", json={"handoff_number": number}, headers=h)
    return h, slug


def _say(client, slug, sid, said):
    return client.post(
        f"/voice/{slug}/respond", data={"CallSid": sid, "From": "+15550001234", "SpeechResult": said}
    ).text


def _end(client, slug, sid, seconds):
    return client.post(
        f"/voice/{slug}/status", data={"CallSid": sid, "CallStatus": "completed", "CallDuration": str(seconds)}
    )


def test_full_transcript_outcome_and_summary(client):
    h, slug = _biz(client, "Call Clinic", "boss@callclinic.com", number="+15615550199")
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-T1", "From": "+15550001234"})
    _say(client, slug, "CA-T1", "")  # silence
    _say(client, slug, "CA-T1", "What are your opening hours?")
    xml = _say(client, slug, "CA-T1", "I need to talk to a person about my bill")
    assert "<Dial>+15615550199</Dial>" in xml
    listed = client.get("/api/calls", headers=h).json()
    assert listed[0]["status"] == "in_progress" and listed[0]["outcome_label"] == "In progress"
    _end(client, slug, "CA-T1", 134)

    call = client.get("/api/calls", headers=h).json()[0]
    assert call["outcome"] == "transferred" and call["length"] == "2 min 14 s" and call["questions"] == 2
    s = call["summary"]
    assert "opening hours" in s and "talk to a person" in s and "AskOwl answered 1 of 2" in s
    assert "transferred" in s and "2 min 14 s" in s

    full = client.get(f"/api/calls/{call['id']}", headers=h).json()
    lines = [(t["speaker"], t["text"]) for t in full["transcript"]]
    assert lines[0][0] == "assistant" and "thanks for calling" in lines[0][1].lower()  # the greeting
    assert ("event", "The caller didn't say anything the phone line could hear.") in lines
    assert ("caller", "What are your opening hours?") in lines
    assert any(sp == "assistant" and "9am" in tx for sp, tx in lines)
    assert lines[-1] == ("event", "Transferred to +15615550199.")
    assert [t["status"] for t in full["tickets"]] == ["ai_resolved", "handoff"]
    # Calls can be found from a ticket's call id; other businesses can't see them.
    assert client.get("/api/calls?call_id=CA-T1", headers=h).json()[0]["id"] == call["id"]
    other = signup(client, "Other Clinic", "boss@othercallclinic.com")["headers"]
    assert client.get(f"/api/calls/{call['id']}", headers=other).status_code == 404
    assert client.get("/api/calls", headers=other).json() == []


def test_other_outcomes_and_repeated_end_webhooks(client):
    h, slug = _biz(client, "Call Shop", "boss@callshop.com")
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-A", "From": "+15550002000"})
    _say(client, slug, "CA-A", "Are you open on Saturday?")
    _say(client, slug, "CA-A", "goodbye")
    _end(client, slug, "CA-A", 40)
    _end(client, slug, "CA-A", 40)  # carriers sometimes repeat the "ended" webhook

    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-B", "From": "+15550002000"})
    _say(client, slug, "CA-B", "Can I speak to a human please?")  # no transfer number: they'll be called back
    _end(client, slug, "CA-B", 25)

    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-C", "From": "+15550002000"})
    _end(client, slug, "CA-C", 6)

    by_id = {c["id"]: c for c in client.get("/api/calls", headers=h).json()}
    outcomes = sorted(c["outcome"] for c in by_id.values())
    assert outcomes == ["answered", "handed_off", "no_question"]
    answered = next(c for c in by_id.values() if c["outcome"] == "answered")
    assert answered["summary"].startswith("The caller asked “Are you open on Saturday?”. AskOwl answered it.")
    handed = next(c for c in by_id.values() if c["outcome"] == "handed_off")
    assert "Passed to the team as ticket #" in handed["summary"]
    full = client.get(f"/api/calls/{handed['id']}", headers=h).json()
    assert "call you back" in full["transcript"][-1]["text"]
    silent = next(c for c in by_id.values() if c["outcome"] == "no_question")
    assert silent["summary"] == "The caller didn't ask a question. The call lasted 6 s."


def test_ai_written_summary_when_a_key_is_set(client, monkeypatch):
    h, slug = _biz(client, "Call Spa", "boss@callspa.com")
    seen = {}

    def fake_generate(system, user, max_tokens=400, **_kw):
        seen["transcript"] = user
        return "Caller asked about Saturday hours and was told 9am to 5pm. No follow-up needed."

    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "generate", fake_generate)
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-AI", "From": "+15550002000"})
    _say(client, slug, "CA-AI", "Are you open Saturday?")
    _end(client, slug, "CA-AI", 30)
    call = client.get("/api/calls", headers=h).json()[0]
    assert call["summary"].startswith("Caller asked about Saturday hours")
    assert "Caller: Are you open Saturday?" in seen["transcript"]


@pytest.fixture
def rx(monkeypatch):
    from app.core import config

    monkeypatch.setattr(config, "WEBHOOK_ALLOW_PRIVATE", True)
    monkeypatch.setattr(webhooks, "INLINE", True)
    webhooks.events_per_org.clear()
    r = Receiver()
    yield r
    r.server.shutdown()


def test_call_ended_webhook(client, rx):
    h, slug = _biz(client, "Call Garage", "boss@callgarage.com")
    client.post("/api/webhooks", json={"url": rx.url, "events": ["call.ended"]}, headers=h)
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-W", "From": "+15550009999"})
    _say(client, slug, "CA-W", "What are your opening hours?")
    _end(client, slug, "CA-W", 61)
    _end(client, slug, "CA-W", 61)
    events = [json.loads(g["body"]) for g in rx.got]
    assert len(events) == 1 and events[0]["event"] == "call.ended"
    d = events[0]["data"]
    assert d["caller"] == "+15550009999" and d["outcome"] == "answered" and d["length"] == "1 min 1 s"
    assert {"speaker": "caller", "text": "What are your opening hours?"} in d["transcript"]
    assert "Call from +15550009999 (1 min 1 s, answered by ai)" in events[0]["summary"]


def test_thanks_goodbye_ends_the_call_instead_of_a_transfer(client):
    h, slug = _biz(client, "Call Bakery", "boss@callbakery.com", number="+15615550111")
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-BYE", "From": "+15550002000"})
    _say(client, slug, "CA-BYE", "Are you open Saturday?")
    xml = _say(client, slug, "CA-BYE", "Thanks, goodbye!")
    assert "<Hangup/>" in xml and "<Dial>" not in xml
    xml = _say(client, slug, "CA-BYE", "No that's all, thank you so much")
    assert "<Hangup/>" in xml and "<Dial>" not in xml
    _end(client, slug, "CA-BYE", 30)
    call = client.get("/api/calls", headers=h).json()[0]
    assert call["outcome"] == "answered" and call["questions"] == 1
    assert "<Dial>" in _say(client, slug, "CA-BYE2", "No signal on my TV, I need a person")  # still a question
