"""Intake questions: set in Settings, asked in the chat form and on the phone, saved on the ticket."""

import re

from tests.conftest import signup
from tests.test_team import _join

QUESTIONS = [
    {"label": "What's the address for the visit?", "kind": "text", "required": True, "channel": "both"},
    {"label": "How urgent is it?", "kind": "choice", "options": ["Today", "This week", "No rush"], "channel": "both"},
    {"label": "Best email for the quote?", "kind": "email", "channel": "web"},
    {"label": "Account number", "kind": "text", "channel": "phone"},
]


def _biz(client, name, email, number=""):
    boss = signup(client, name, email)
    h, slug = boss["headers"], boss["org"]["slug"]
    if number:
        client.patch("/api/settings", json={"handoff_number": number}, headers=h)
    r = client.put("/api/settings/intake", json={"questions": QUESTIONS}, headers=h)
    assert r.status_code == 200, r.text
    return boss, h, slug, r.json()["questions"]


def test_settings_rules(client):
    boss, h, slug, qs = _biz(client, "Intake Plumbing", "boss@intakeplumbing.com")
    assert [q["kind"] for q in qs] == ["text", "choice", "email", "text"] and all(q["id"] for q in qs)
    again = client.put("/api/settings/intake", json={"questions": qs}, headers=h).json()["questions"]
    assert [q["id"] for q in again] == [q["id"] for q in qs]  # ids stay the same when saved again

    bad = [
        ([{"label": "Q"}] * 7, "up to 6"),
        ([{"label": "  "}], "needs some text"),
        ([{"label": "Pick one", "kind": "choice", "options": ["Only one"]}], "between 2 and 10"),
    ]
    for questions, msg in bad:
        r = client.put("/api/settings/intake", json={"questions": questions}, headers=h)
        assert r.status_code in (400, 422) and (r.status_code == 422 or msg in r.json()["detail"]), (msg, r.text)

    agent, _ = _join(client, h, "sam@intakeplumbing.com", "agent")
    assert client.get("/api/settings/intake", headers=agent["headers"]).status_code == 200
    assert client.put("/api/settings/intake", json={"questions": []}, headers=agent["headers"]).status_code == 403


def test_chat_form_answers(client):
    boss, h, slug, qs = _biz(client, "Intake Electric", "boss@intakeelectric.com")
    cfg = client.get(f"/api/public/{slug}/config").json()
    assert [q["label"] for q in cfg["intake"]] == [QUESTIONS[0]["label"], QUESTIONS[1]["label"], QUESTIONS[2]["label"]]
    assert cfg["intake"][1]["options"] == ["Today", "This week", "No rush"]  # phone-only question isn't shown

    r = client.post(f"/api/public/{slug}/ask", json={"question": "I need to talk to a person"}).json()
    url = f"/api/public/{slug}/tickets/{r['ticket_id']}/contact"
    base = {"key": r["contact_key"], "name": "Ana", "contact": "ana@example.com"}
    ids = {q["label"]: q["id"] for q in qs}
    addr, urgent, mail = ids[QUESTIONS[0]["label"]], ids[QUESTIONS[1]["label"]], ids[QUESTIONS[2]["label"]]

    missing = client.post(url, json=base | {"answers": {urgent: "Today"}})
    assert missing.status_code == 400 and "address" in missing.json()["detail"]
    bad_mail = client.post(url, json=base | {"answers": {addr: "12 Elm St", mail: "not-an-email"}})
    assert bad_mail.status_code == 400 and "email" in bad_mail.json()["detail"]
    bad_choice = client.post(url, json=base | {"answers": {addr: "12 Elm St", urgent: "Yesterday"}})
    assert bad_choice.status_code == 400

    ok = client.post(url, json=base | {"answers": {addr: "12 Elm St, Boston", urgent: "Today", "unknown": "x"}})
    assert ok.status_code == 200, ok.text
    t = client.get(f"/api/tickets/{r['ticket_id']}", headers=h).json()
    assert t["intake"] == [
        {"q": QUESTIONS[0]["label"], "a": "12 Elm St, Boston"},
        {"q": "How urgent is it?", "a": "Today"},
    ]


def _xml_action(xml):
    m = re.search(r'<Gather[^>]*action="([^"]+)"', xml)
    return m.group(1).replace("&amp;", "&") if m else ""


def test_phone_asks_the_questions_before_transferring(client):
    boss, h, slug, qs = _biz(client, "Intake HVAC", "boss@intakehvac.com", number="+15615550123")
    caller = {"CallSid": "CA-IN", "From": "+15550004444"}
    client.post(f"/voice/{slug}/incoming", data=caller)
    xml = client.post(
        f"/voice/{slug}/respond", data=caller | {"SpeechResult": "I need a person, my heating broke"}
    ).text
    assert "Before I pass this on, I have 3 quick questions." in xml and "<Dial>" not in xml
    assert "What's the address for the visit?" in xml
    step1 = _xml_action(xml)
    assert "/intake?t=" in step1 and "&i=0" in step1
    path = step1.split("://", 1)[-1].split("/", 1)[1]

    # Silence on a required question: asked once more, then AskOwl moves on.
    again = client.post("/" + path, data=caller | {"SpeechResult": ""}).text
    assert "didn't catch that" in again and "&amp;r=1" in again

    xml2 = client.post("/" + path, data=caller | {"SpeechResult": "42 Oak Avenue, Quincy"}).text
    assert "How urgent is it? You can say Today, This week or No rush." in xml2
    path2 = _xml_action(xml2).split("://", 1)[-1].split("/", 1)[1]
    xml3 = client.post("/" + path2, data=caller | {"SpeechResult": "it's pretty urgent, today if possible"}).text
    assert "Account number" in xml3  # phone-only question; the email one is only in the chat
    path3 = _xml_action(xml3).split("://", 1)[-1].split("/", 1)[1]
    end = client.post("/" + path3, data=caller | {"SpeechResult": "A C 7 7 1"}).text
    assert "<Dial>+15615550123</Dial>" in end and "ticket number is" in end

    tid = int(re.search(r"t=(\d+)", step1).group(1))
    t = client.get(f"/api/tickets/{tid}", headers=h).json()
    assert t["intake"] == [
        {"q": "What's the address for the visit?", "a": "42 Oak Avenue, Quincy"},
        {"q": "How urgent is it?", "a": "Today"},
        {"q": "Account number", "a": "A C 7 7 1"},
    ]
    client.post(f"/voice/{slug}/status", data=caller | {"CallStatus": "completed", "CallDuration": "95"})
    call = client.get("/api/calls", headers=h).json()[0]
    full = client.get(f"/api/calls/{call['id']}", headers=h).json()
    said = [x["text"] for x in full["transcript"] if x["speaker"] == "caller"]
    assert "42 Oak Avenue, Quincy" in said and call["outcome"] == "transferred"

    # A forged answer (wrong key) is ignored.
    forged = client.post(f"/voice/{slug}/intake?t={tid}&k=wrong&i=0", data=caller | {"SpeechResult": "hacked"}).text
    assert "not set up" in forged
    assert client.get(f"/api/tickets/{tid}", headers=h).json()["intake"][0]["a"] == "42 Oak Avenue, Quincy"


def test_no_questions_means_no_change(client):
    boss = signup(client, "Plain Phone", "boss@plainphone.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    client.patch("/api/settings", json={"handoff_number": "+15615550100"}, headers=h)
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-PL", "From": "+15550002000"})
    xml = client.post(
        f"/voice/{slug}/respond", data={"CallSid": "CA-PL", "SpeechResult": "Can I talk to a person?"}
    ).text
    assert "<Dial>+15615550100</Dial>" in xml and "quick question" not in xml
    assert client.get(f"/api/public/{slug}/config").json()["intake"] == []
