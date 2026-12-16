"""Test calls in the browser run the real phone-line code, with no phone company and no minutes."""

from app.services import testcall
from tests.conftest import signup
from tests.test_spanish import fake_translator  # noqa: F401, F811 - pytest fixture

DOC = b"# Opening hours\nWe are open Monday to Friday, 9 AM to 5 PM.\n\n# Cleaning\nA cleaning costs $99.\n"


def _biz(client, name, email):
    boss = signup(client, name, email)
    h = boss["headers"]
    r = client.post("/api/documents", files={"files": ("faq.md", DOC, "text/markdown")}, headers=h)
    assert r.status_code == 201, r.text
    return boss, h


def _step(client, h, call_id, nxt, speech="", digits=""):
    r = client.post(
        "/api/voice/test/step",
        json={"call_id": call_id, "action": nxt["action"], "speech": speech, "digits": digits},
        headers=h,
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_parse_turns_twiml_into_steps():
    twiml = (
        '<?xml version="1.0"?><Response><Gather input="speech dtmf" action="https://x/voice/a/respond" '
        'language="en-US"><Say voice="Polly.Joanna">Hello.</Say><Say language="es-US">Para español, oprima dos.</Say>'
        "</Gather><Say>Sorry, I didn't hear anything.</Say></Response>"
    )
    p = testcall.parse(twiml)
    assert [(x["text"], x["lang"]) for x in p["say"]] == [("Hello.", "en"), ("Para español, oprima dos.", "es")]
    assert p["next"]["type"] == "listen" and p["next"]["keys"] is True and p["next"]["action"].endswith("/respond")
    assert p["next"]["fallback"][0]["text"].startswith("Sorry") and p["next"]["silence"] == ""
    assert testcall.parse("<Response><Say>Bye.</Say><Hangup/></Response>")["next"] == {"type": "hangup"}
    dial = testcall.parse("<Response><Say>One moment.</Say><Dial>+15125550100</Dial></Response>")
    assert dial["next"] == {"type": "transfer", "number": "+15125550100"}


def test_a_test_call_answers_and_ends_with_a_summary(client):
    boss, h = _biz(client, "Test Call Dental", "boss@testcalldental.com")
    r = client.post("/api/voice/test/start", headers=h)
    assert r.status_code == 200, r.text
    start = r.json()
    assert start["call_id"].startswith("test-") and "Test Call Dental" in start["say"][0]["text"]
    assert start["next"]["type"] == "listen"
    a = _step(client, h, start["call_id"], start["next"], "How much is a cleaning?")
    assert "$99" in a["say"][0]["text"] and a["next"]["type"] == "listen"
    bye = _step(client, h, start["call_id"], a["next"], "That's all, thanks, goodbye")
    assert bye["next"]["type"] == "hangup"
    end = client.post("/api/voice/test/end", json={"call_id": start["call_id"]}, headers=h).json()
    assert end["summary"] and end["outcome"]
    calls = client.get("/api/calls", headers=h).json()
    mine = [c for c in calls if c["test"]]
    assert mine and mine[0]["caller"].startswith("Test call")
    # No minutes used, not counted as a phone call, the question is a Try it ticket
    usage = client.get("/api/voice/usage", headers=h).json()
    assert usage["month_minutes"] == 0 and usage["calls"] == []
    tix = client.get("/api/tickets", headers=h).json()
    assert any(t["channel"] == "playground" and "cleaning" in t["question"] for t in tix)


def test_spanish_key_and_handoff_with_questions_and_transfer(client, fake_translator):  # noqa: F811
    boss, h = _biz(client, "Transfer Dental", "boss@transferdental.com")
    assert client.put("/api/settings/languages", json={"spanish": True}, headers=h).status_code == 200
    client.patch("/api/settings", json={"handoff_number": "+15125550100"}, headers=h)
    client.put(
        "/api/settings/intake",
        json={"questions": [{"label": "What's your name?", "kind": "text", "required": True, "channel": "both"}]},
        headers=h,
    )
    start = client.post("/api/voice/test/start", headers=h).json()
    assert start["next"]["keys"] is True and any(s["lang"] == "es" for s in start["say"])
    es = _step(client, h, start["call_id"], start["next"], digits="2")
    assert es["say"][0]["lang"] == "es" and es["next"]["lang"] == "es"
    # Back to a fresh English call for the handoff
    start = client.post("/api/voice/test/start", headers=h).json()
    offer = _step(client, h, start["call_id"], start["next"], "Do you fix broken cars?")
    assert "pass you to our team" in offer["say"][0]["text"]  # asks before passing the call on
    ask = _step(client, h, start["call_id"], offer["next"], "Yes please")
    assert ask["next"]["type"] == "listen" and "/intake" in ask["next"]["action"]
    assert ask["next"]["silence"]  # a required question is asked again if nothing is heard
    done = _step(client, h, start["call_id"], ask["next"], "Sam Rivera")
    assert done["next"] == {"type": "transfer", "number": "+15125550100"}


def test_test_calls_belong_to_their_business(client):
    boss, h = _biz(client, "Own Line Dental", "boss@ownline.com")
    other = signup(client, "Other Line Dental", "boss@otherline.com")
    start = client.post("/api/voice/test/start", headers=h).json()
    r = client.post(
        "/api/voice/test/step",
        json={"call_id": start["call_id"], "action": start["next"]["action"], "speech": "hi"},
        headers=other["headers"],
    )
    assert r.status_code == 400  # not their call
    r = client.post(
        "/api/voice/test/step",
        json={"call_id": start["call_id"], "action": "https://x/voice/someone-else/respond", "speech": "hi"},
        headers=h,
    )
    assert r.status_code == 400  # not this business's line
    assert client.post("/api/voice/test/start").status_code == 401


def test_each_business_chooses_its_phone_voice(client):
    boss, h = _biz(client, "British Voice Dental", "boss@britishvoice.com")
    s = client.get("/api/settings", headers=h).json()
    assert s["voice_style"] == "us_female" and {v["key"] for v in s["voices"]} >= {"gb_male", "in_female", "au_female"}
    assert client.patch("/api/settings", json={"voice_style": "gb_male"}, headers=h).json()["voice_style"] == "gb_male"
    assert client.patch("/api/settings", json={"voice_style": "klingon"}, headers=h).status_code == 422
    # The real phone line speaks with it...
    r = client.post(f"/voice/{boss['org']['slug']}/incoming", data={"CallSid": "CA-voice-1", "From": "+15125550199"})
    assert 'voice="Polly.Brian"' in r.text and "Polly.Joanna" not in r.text
    # ...and the test call tells the browser to match a British male voice
    start = client.post("/api/voice/test/start", headers=h).json()
    assert start["say"][0]["accent"] == "en-GB" and start["say"][0]["gender"] == "m"
