"""Spam calls: block and allow lists, the robot check, sales scripts, auto-blocking, and the team's controls."""

import re

from app.services import spam
from tests.conftest import signup

DOC = b"# Hours\nWe are open Monday to Friday, 9 AM to 5 PM.\n"


def _biz(client, name, email):
    boss = signup(client, name, email)
    h, slug = boss["headers"], boss["org"]["slug"]
    client.post("/api/documents", files={"files": ("faq.md", DOC, "text/markdown")}, headers=h)
    return h, slug


def _call(client, slug, sid, caller, **extra):
    return client.post(f"/voice/{slug}/incoming", data={"CallSid": sid, "From": caller, **extra}).text


def _end(client, slug, sid, seconds="5"):
    client.post(f"/voice/{slug}/status", data={"CallSid": sid, "CallStatus": "completed", "CallDuration": seconds})


def _calls(client, h):
    r = client.get("/api/calls", headers=h).json()
    return {c["id"]: c for c in (r if isinstance(r, list) else r["calls"])}


def _by_sid(client, h, slug, n=0):
    return sorted(_calls(client, h).values(), key=lambda c: c["id"])[n]


# ---------------- pieces ----------------
def test_numbers_are_normalized():
    assert spam.normalize("+1 (555) 010-0100") == "+15550100100"
    assert spam.normalize("555-010-0100") == "+15550100100"
    assert spam.normalize("0044 20 7946 0000") == "+442079460000"
    assert spam.normalize("+1900*") == "+1900*"
    for hidden in ("", "anonymous", "Restricted", "+266696687", "unknown"):
        assert spam.normalize(hidden) == "" and spam.is_hidden(hidden)


def test_caller_id_signals():
    assert spam.caller_id_problem({"StirVerstat": "TN-Validation-Failed-A"})  # Twilio
    assert spam.caller_id_problem({"StirVerstat": "TN-Validation-Passed-C"})
    assert not spam.caller_id_problem({"StirVerstat": "TN-Validation-Passed-A"})
    assert spam.caller_id_problem({"ShakenStirValidated": "false"})  # Telnyx
    assert spam.caller_id_problem({"ShakenStirAttestation": "C"})
    assert not spam.caller_id_problem({"ShakenStirValidated": "true", "ShakenStirAttestation": "A"})
    assert not spam.caller_id_problem({})  # nothing sent: not a warning sign


def test_sales_scripts_but_not_customers():
    for s in [
        "Hi, we're calling about your car's extended warranty",
        "We need to verify your Google business listing",
        "This is an automated message, press 1 to speak with an agent",
        "Llamamos por la garantía extendida de su auto",
    ]:
        assert spam.is_sales_call(s), s
    for s in [
        "Do you sell extended warranties on the TVs?",  # a real customer of a shop
        "What are your hours on Saturday?",
        "I want to update my Google calendar booking",
        "I'm calling about my appointment",
    ]:
        assert not spam.is_sales_call(s), s


# ---------------- phone ----------------
def test_blocked_number_is_rejected_without_answering(client):
    h, slug = _biz(client, "Block Dental", "boss@blockdental.com")
    r = client.post("/api/spam/numbers", json={"number": "555 010 7777", "kind": "block", "note": "pest"}, headers=h)
    assert r.status_code == 201 and r.json()["number"] == "+15550107777"
    x = _call(client, slug, "CA-sp1", "+15550107777")
    assert "<Reject" in x and "<Gather" not in x and "<Say" not in x
    c = _by_sid(client, h, slug)
    assert c["outcome"] == "spam" and c["outcome_label"] == "Spam blocked" and "block list" in c["spam_reason"]
    assert c["seconds"] == 0
    # prefix rules
    client.post("/api/spam/numbers", json={"number": "+1900*", "kind": "block"}, headers=h)
    assert "<Reject" in _call(client, slug, "CA-sp2", "+19005551234")
    assert "<Reject" not in _call(client, slug, "CA-sp3", "+15550101234")
    assert client.get("/api/spam", headers=h).json()["blocked_this_month"] == 2


def test_hidden_number_gets_robot_check(client):
    h, slug = _biz(client, "Robot Dental", "boss@robotdental.com")
    x = _call(client, slug, "CA-r1", "anonymous")
    assert "press 1" in x and 'input="dtmf"' in x and "/screen" in x and "<Redirect" in x
    assert "virtual assistant" not in x  # the assistant hasn't answered yet
    x = client.post(f"/voice/{slug}/screen", data={"CallSid": "CA-r1", "Digits": "1"}).text
    assert "virtual assistant" in x and 'input="speech' in x
    x = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-r1", "SpeechResult": "What are your hours?"}).text
    assert "Monday" in x
    _end(client, slug, "CA-r1")
    c = _by_sid(client, h, slug)
    assert c["outcome"] == "answered" and "Hidden number" in c["spam_reason"]

    # A robot doesn't press anything: the call ends, no ticket, marked spam
    _call(client, slug, "CA-r2", "Restricted")
    x = client.post(f"/voice/{slug}/screen", data={"CallSid": "CA-r2"}).text
    assert "Goodbye" in x and "<Hangup/>" in x
    _end(client, slug, "CA-r2", "7")
    c = _by_sid(client, h, slug, 1)
    assert c["outcome"] == "spam" and c["spam_reason"].startswith("Didn't pass the robot check")
    assert client.get("/api/tickets", headers=h).json()[0]["question"] == "What are your hours?"  # only the real one


def test_failed_caller_id_and_hang_up_during_check(client):
    h, slug = _biz(client, "Verstat Dental", "boss@verstatdental.com")
    x = _call(client, slug, "CA-v1", "+15550103333", StirVerstat="TN-Validation-Failed-A")
    assert "press 1" in x
    _end(client, slug, "CA-v1", "4")  # hung up instead of pressing 1
    c = _by_sid(client, h, slug)
    assert c["outcome"] == "spam" and c["spam_reason"].startswith("Hung up at the robot check")
    x = _call(client, slug, "CA-v2", "+15550104444", StirVerstat="TN-Validation-Passed-A")
    assert "virtual assistant" in x  # verified callers go straight through


def test_repeat_failures_block_the_number(client):
    h, slug = _biz(client, "Auto Dental", "boss@autodental.com")
    for i in range(2):
        _call(client, slug, f"CA-a{i}", "+15550105555", ShakenStirValidated="false")
        client.post(f"/voice/{slug}/screen", data={"CallSid": f"CA-a{i}", "Digits": "9"})
    numbers = client.get("/api/spam", headers=h).json()["numbers"]
    assert numbers[0]["number"] == "+15550105555" and numbers[0]["auto"] and numbers[0]["kind"] == "block"
    assert "<Reject" in _call(client, slug, "CA-a3", "+15550105555")


def test_too_many_calls_in_a_row_get_checked(client):
    h, slug = _biz(client, "Burst Dental", "boss@burstdental.com")
    for i in range(spam.BURST_CALLS):
        assert "virtual assistant" in _call(client, slug, f"CA-b{i}", "+15550106666")
    assert "press 1" in _call(client, slug, "CA-b9", "+15550106666")


def test_sales_call_is_ended_and_blocked(client):
    h, slug = _biz(client, "Sales Dental", "boss@salesdental.com")
    _call(client, slug, "CA-s1", "+15550108888")
    x = client.post(
        f"/voice/{slug}/respond",
        data={"CallSid": "CA-s1", "SpeechResult": "We're calling about your vehicle's extended warranty"},
    ).text
    assert "not interested" in x and "<Hangup/>" in x
    _end(client, slug, "CA-s1", "12")
    c = _by_sid(client, h, slug)
    assert c["outcome"] == "spam" and "extended warranty" in c["spam_reason"]
    assert client.get("/api/tickets", headers=h).json() == []  # no ticket, no alert
    assert client.get("/api/spam", headers=h).json()["numbers"][0]["number"] == "+15550108888"


def test_strict_mode_and_allow_list(client):
    h, slug = _biz(client, "Strict Dental", "boss@strictdental.com")
    r = client.put("/api/spam/settings", json={"mode": "strict", "auto_block": True, "end_sales": True}, headers=h)
    assert r.status_code == 200 and r.json()["mode"] == "strict"
    assert "press 1" in _call(client, slug, "CA-t1", "+15550109001")  # never called before
    client.post(f"/voice/{slug}/screen", data={"CallSid": "CA-t1", "Digits": "1"})
    _end(client, slug, "CA-t1")
    assert "virtual assistant" in _call(client, slug, "CA-t2", "+15550109001")  # known now
    client.post("/api/spam/numbers", json={"number": "+15550109002", "kind": "allow"}, headers=h)
    assert "virtual assistant" in _call(client, slug, "CA-t3", "+15550109002")  # allowed numbers skip it


def test_off_mode_still_uses_block_list(client):
    h, slug = _biz(client, "Off Dental", "boss@offdental.com")
    client.put("/api/spam/settings", json={"mode": "off", "auto_block": False, "end_sales": False}, headers=h)
    assert "virtual assistant" in _call(client, slug, "CA-o1", "anonymous")
    client.post("/api/spam/numbers", json={"number": "+15550100001", "kind": "block"}, headers=h)
    assert "<Reject" in _call(client, slug, "CA-o2", "+15550100001")
    x = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-o1", "SpeechResult": "car extended warranty"}).text
    assert "not interested" not in x  # ending sales calls is off


def test_team_controls_and_roles(client):
    h, slug = _biz(client, "Controls Dental", "boss@controlsdental.com")
    _call(client, slug, "CA-c1", "+15550100002")
    client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-c1", "SpeechResult": "This is an automated message"})
    _end(client, slug, "CA-c1")
    cid = _by_sid(client, h, slug)["id"]
    # It was a real customer after all
    r = client.post(f"/api/spam/calls/{cid}/not-spam", headers=h)
    assert r.status_code == 200 and r.json()["kind"] == "allow"
    c = _by_sid(client, h, slug)
    assert c["outcome"] != "spam" and c["spam_reason"].startswith("Marked not spam")
    assert "virtual assistant" in _call(client, slug, "CA-c2", "+15550100002")
    # Block from a call; remove a rule
    r = client.post(f"/api/spam/calls/{cid}/block", headers=h)
    assert r.status_code == 200 and r.json()["kind"] == "block"
    rid = r.json()["id"]
    assert client.delete(f"/api/spam/numbers/{rid}", headers=h).status_code == 204
    # Bad input
    r = client.post("/api/spam/numbers", json={"number": "abc", "kind": "block"}, headers=h)
    assert r.status_code == 400
    _call(client, slug, "CA-c3", "anonymous")
    hid = max(_calls(client, h))
    assert client.post(f"/api/spam/calls/{hid}/block", headers=h).status_code == 400
    # Other businesses can't touch this one's calls
    other = signup(client, "Other Spam Co", "boss@otherspam.com")
    assert client.post(f"/api/spam/calls/{cid}/block", headers=other["headers"]).status_code == 404
    assert client.delete(f"/api/spam/numbers/{rid}", headers=other["headers"]).status_code == 404
    assert re.match(r"\d+", str(client.get("/api/spam", headers=other["headers"]).json()["blocked_this_month"]))
