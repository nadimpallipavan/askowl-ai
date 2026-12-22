"""Real-time calls (Conversation Relay): sentences are spoken as soon as they're written and checked, the
caller can interrupt, and handoffs/goodbyes carry on in the normal call flow."""

import json
import re
import uuid

import pytest
from starlette.websockets import WebSocketDisconnect

from app.core import config
from app.services import llm, rag
from tests.conftest import signup

DOC = b"""# HBO
HBO costs $15.99 per month and is on channels 501 to 506.

# Cloud DVR
Every plan includes 50 hours of cloud DVR. Upgrading to 200 hours costs $5 per month.
"""


class FakeStream:
    """Stands in for Claude writing an answer piece by piece."""

    def __init__(self):
        self.pieces: list[str] = []
        self.calls = 0

    def __call__(self, system, user, max_tokens=400, **_kw):
        self.calls += 1
        yield from self.pieces


@pytest.fixture
def ai(monkeypatch):
    fake = FakeStream()
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "stream", fake)
    monkeypatch.setattr(llm, "generate", lambda *a, **k: None)  # rewrites keep the question as it is
    monkeypatch.setattr(config, "PUBLIC_BASE_URL", "https://askowl.example")
    return fake


def _business(client, realtime=True):
    boss = signup(client, "Live TV Co", f"boss-{uuid.uuid4().hex[:8]}@livetv.com")
    h = boss["headers"]
    client.post("/api/documents", files={"files": ("faq.md", DOC, "text/markdown")}, headers=h)
    r = client.patch("/api/settings", json={"voice_realtime": realtime}, headers=h)
    assert r.json()["voice_realtime"] is realtime
    return boss["org"]["slug"], h


def _start(client, slug):
    sid = "CA-rt-" + uuid.uuid4().hex[:10]
    twiml = client.post(f"/voice/{slug}/incoming", data={"CallSid": sid, "From": "+15125550177"}).text
    m = re.search(r'name="key" value="([0-9a-f]+)"', twiml)
    return sid, twiml, (m.group(1) if m else "")


def _texts(ws, until_last=True):
    """Read text messages until the end of an answer (an empty token with last=true)."""
    out = []
    while True:
        msg = ws.receive_json()
        out.append(msg)
        if msg["type"] == "end" or (until_last and msg["type"] == "text" and msg["token"] == "" and msg["last"]):
            return out


def _setup(ws, sid, key):
    ws.send_json({"type": "setup", "callSid": sid, "customParameters": {"call": sid, "key": key}})
    return ws.receive_json()  # the greeting


def test_only_real_follow_ups_are_rewritten():
    assert rag.needs_rewrite("Does it come with DVR too?")
    assert rag.needs_rewrite("And Showtime?")
    assert not rag.needs_rewrite("How much does HBO cost per month?")


def test_the_call_connects_with_the_chosen_voice(client, ai):
    slug, h = _business(client)
    client.patch("/api/settings", json={"voice_style": "gb_male"}, headers=h)
    sid, twiml, key = _start(client, slug)
    assert "<ConversationRelay" in twiml and 'url="wss://askowl.example/voice/' in twiml
    assert 'voice="Brian-Neural"' in twiml and 'ttsProvider="Amazon"' in twiml and key
    assert f'action="https://askowl.example/voice/{slug}/relay-done"' in twiml
    client.patch("/api/settings", json={"voice_provider": "telnyx"}, headers=h)
    _, twiml, _ = _start(client, slug)
    assert 'voice="Polly.Brian-Neural"' in twiml and "ttsProvider" not in twiml


def test_switch_off_or_no_https_uses_the_normal_flow(client, ai, monkeypatch):
    slug, _ = _business(client, realtime=False)
    assert "<Gather" in _start(client, slug)[1]
    slug, _ = _business(client)
    monkeypatch.setattr(config, "PUBLIC_BASE_URL", "http://localhost:8000")  # carriers need wss://
    assert "<Gather" in _start(client, slug)[1]


def test_strangers_cant_open_the_connection(client, ai):
    slug, _ = _business(client)
    sid, _, _ = _start(client, slug)
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        ws.send_json({"type": "setup", "customParameters": {"call": sid, "key": "0" * 32}})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_sentences_are_spoken_as_they_are_written(client, ai):
    slug, h = _business(client)
    sid, _, key = _start(client, slug)
    ai.pieces = ["HBO is $15", ".99 a month. ", "You'll find it on channels ", "501 to 506."]
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        hello = _setup(ws, sid, key)
        assert hello["type"] == "text" and "Live TV Co" in hello["token"]
        ws.send_json({"type": "prompt", "voicePrompt": "How much is HBO?", "lang": "en-US", "last": True})
        msgs = _texts(ws)
        spoken = [m["token"].strip() for m in msgs if m["token"].strip()]
        assert spoken[:2] == ["HBO is $15.99 a month.", "You'll find it on channels 501 to 506."]
        assert "anything else" in spoken[2].lower() and len(spoken) == 3
    calls = client.get("/api/calls", headers=h).json()
    detail = client.get(f"/api/calls/{calls[0]['id']}", headers=h).json()
    lines = [t["text"] for t in detail["transcript"]]
    assert "How much is HBO?" in lines and any(x.startswith("Reply started in") for x in lines)


def test_a_made_up_number_stops_the_answer(client, ai):
    slug, _ = _business(client)
    sid, _, key = _start(client, slug)
    ai.pieces = ["HBO is $15.99 a month. ", "This week only it's $9.99!"]
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        _setup(ws, sid, key)
        ws.send_json({"type": "prompt", "voicePrompt": "How much is HBO?", "last": True})
        spoken = " ".join(m["token"] for m in _texts(ws))
    assert "15.99" in spoken and "9.99" not in spoken


def test_a_made_up_first_sentence_reads_the_document_instead(client, ai):
    slug, _ = _business(client)
    sid, _, key = _start(client, slug)
    ai.pieces = ["HBO is only $9.99 a month."]
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        _setup(ws, sid, key)
        ws.send_json({"type": "prompt", "voicePrompt": "How much is HBO?", "last": True})
        spoken = " ".join(m["token"] for m in _texts(ws))
    assert "15.99" in spoken and "9.99" not in spoken.replace("15.99", "")


def test_not_in_the_documents_hands_off_with_a_ticket(client, ai):
    slug, h = _business(client)
    client.patch("/api/settings", json={"handoff_number": "+15125550100"}, headers=h)
    sid, _, key = _start(client, slug)
    ai.pieces = ["UNKNOWN"]
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        _setup(ws, sid, key)
        ws.send_json({"type": "prompt", "voicePrompt": "How much is HBO?", "last": True})
        offer = " ".join(m["token"] for m in _texts(ws))  # asks first instead of passing the call on
        assert "Would you like me to pass you to our team" in offer
        ws.send_json({"type": "prompt", "voicePrompt": "Yes please", "last": True})
        end = ws.receive_json()
    assert end["type"] == "end"
    data = json.loads(end["handoffData"])
    assert data["action"] == "handoff" and data["ticket"]
    form = {"CallSid": sid, "HandoffData": end["handoffData"], "CallStatus": "in-progress"}
    done = client.post(f"/voice/{slug}/relay-done", data=form).text
    assert f"{data['ticket']}" in done and "<Dial>+15125550100</Dial>" in done
    forged = dict(data, k="0" * 32)
    bad = client.post(f"/voice/{slug}/relay-done", data={"CallSid": sid, "HandoffData": json.dumps(forged)}).text
    assert "<Dial>" not in bad


def test_handoff_questions_continue_in_the_normal_flow(client, ai):
    slug, h = _business(client)
    client.put(
        "/api/settings/intake",
        json={"questions": [{"label": "What's your name?", "kind": "text", "required": True, "channel": "both"}]},
        headers=h,
    )
    sid, _, key = _start(client, slug)
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        _setup(ws, sid, key)
        ws.send_json({"type": "prompt", "voicePrompt": "Can I speak to a real person?", "last": True})
        end = _texts(ws, until_last=False)[-1]
    assert json.loads(end["handoffData"])["action"] == "intake"
    done = client.post(f"/voice/{slug}/relay-done", data={"CallSid": sid, "HandoffData": end["handoffData"]}).text
    assert "/intake?" in done and "name" in done


def test_goodbye_and_dropped_connection(client, ai):
    slug, _ = _business(client)
    sid, _, key = _start(client, slug)
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        _setup(ws, sid, key)
        ws.send_json({"type": "prompt", "voicePrompt": "No thanks, goodbye", "last": True})
        end = ws.receive_json()
    assert end["type"] == "end"
    done = client.post(f"/voice/{slug}/relay-done", data={"CallSid": sid, "HandoffData": end["handoffData"]}).text
    assert "<Hangup/>" in done
    sid2, _, _ = _start(client, slug)  # connection failed, caller still there: carry on normally
    again = client.post(f"/voice/{slug}/relay-done", data={"CallSid": sid2, "CallStatus": "in-progress"}).text
    assert "<Gather" in again


def test_pressing_2_switches_to_spanish(client, ai, monkeypatch):
    from app.services import voice

    monkeypatch.setattr(voice, "spanish_on", lambda org: True)
    slug, _ = _business(client)
    sid, twiml, key = _start(client, slug)
    assert '<Language code="es-US"' in twiml and 'dtmfDetection="true"' in twiml
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        ws.send_json({"type": "setup", "customParameters": {"call": sid, "key": key}})
        ws.receive_json()  # greeting
        offer = ws.receive_json()
        assert offer["lang"] == "es-US" and "español" in offer["token"]
        ws.send_json({"type": "dtmf", "digit": "2"})
        switch = ws.receive_json()
        assert switch == {"type": "language", "ttsLanguage": "es-US", "transcriptionLanguage": "es-US"}
        hola = ws.receive_json()
        assert hola["type"] == "text" and hola["lang"] == "es-US"


def test_browser_test_call_uses_the_live_connection(client, ai):
    slug, h = _business(client)
    start = client.post("/api/voice/test/start", headers=h).json()
    n = start["next"]
    assert n["type"] == "relay" and n["path"] == f"/voice/{slug}/relay" and n["key"]
    assert n["voices"]["en"] == {"accent": "en-US", "gender": "f"}
    ai.pieces = ["UNKNOWN"]
    with client.websocket_connect(n["path"]) as ws:
        _setup(ws, n["call"], n["key"])
        ws.send_json({"type": "prompt", "voicePrompt": "How much is HBO?", "last": True})
        _texts(ws)  # "Would you like me to pass you to our team...?"
        ws.send_json({"type": "prompt", "voicePrompt": "Yes", "last": True})
        end = ws.receive_json()
    step = client.post(
        "/api/voice/test/step",
        json={"call_id": start["call_id"], "action": n["done"], "handoff": end["handoffData"]},
        headers=h,
    ).json()
    assert step["next"]["type"] == "hangup" and any("ticket" in s["text"].lower() for s in step["say"])


def test_interruptions_are_noted_in_the_transcript(client, ai):
    slug, h = _business(client)
    sid, _, key = _start(client, slug)
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        _setup(ws, sid, key)
        ws.send_json({"type": "interrupt", "utteranceUntilInterrupt": "Hi, thanks for calling"})
        ws.send_json({"type": "prompt", "voicePrompt": "No thanks, goodbye", "last": True})
        assert ws.receive_json()["type"] == "end"
    call = client.get("/api/calls", headers=h).json()[0]
    lines = [t["text"] for t in client.get(f"/api/calls/{call['id']}", headers=h).json()["transcript"]]
    assert "The caller interrupted after “Hi, thanks for calling”." in lines


def test_saying_no_to_the_team_keeps_the_conversation_going(client, ai):
    slug, _ = _business(client)
    sid, _, key = _start(client, slug)
    ai.pieces = ["UNKNOWN"]
    with client.websocket_connect(f"/voice/{slug}/relay") as ws:
        _setup(ws, sid, key)
        ws.send_json({"type": "prompt", "voicePrompt": "Do you sell pizza?", "last": True})
        _texts(ws)
        ws.send_json({"type": "prompt", "voicePrompt": "No thanks", "last": True})
        reply = " ".join(m["token"] for m in _texts(ws))
        assert "What else can I help you with?" in reply
        ai.pieces = ["HBO is $15.99 a month."]
        ws.send_json({"type": "prompt", "voicePrompt": "How much is HBO?", "last": True})
        assert "15.99" in " ".join(m["token"] for m in _texts(ws))
