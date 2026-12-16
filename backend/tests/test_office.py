"""Office hours: open or closed, what chat and phone say after hours, after-hours transfers and tags."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.services import office
from tests.conftest import signup

NY = ZoneInfo("America/New_York")
WEEKDAYS = [{"day": d, "start": "09:00", "end": "17:00"} for d in range(5)]
DOC = b"# Insurance\nWe accept Delta Dental and Aetna.\n"

MON_10AM = datetime(2026, 12, 14, 10, 0, tzinfo=NY)  # a Monday
MON_8PM = datetime(2026, 12, 14, 20, 0, tzinfo=NY)
FRI_6PM = datetime(2026, 12, 18, 18, 0, tzinfo=NY)
CHRISTMAS = datetime(2026, 12, 25, 11, 0, tzinfo=NY)


@pytest.fixture
def clock(monkeypatch):
    def set_time(at):
        monkeypatch.setattr(office, "_now", lambda: at)

    set_time(MON_10AM)
    return set_time


def _biz(client, name, email, **extra):
    boss = signup(client, name, email)
    h, slug = boss["headers"], boss["org"]["slug"]
    client.post("/api/documents", files={"files": ("faq.md", DOC, "text/markdown")}, headers=h)
    body = {
        "enabled": True,
        "timezone": "America/New_York",
        "hours": WEEKDAYS,
        "closed": [{"from": "2026-12-24", "to": "2026-12-26", "note": "Christmas"}],
        "message": "",
        "after_hours_number": "",
    } | extra
    r = client.put("/api/settings/hours", json=body, headers=h)
    assert r.status_code == 200, r.text
    return h, slug


def _ask(client, slug, q):
    return client.post(f"/api/public/{slug}/ask", json={"question": q}).json()


def test_open_or_closed(client, clock):
    h, slug = _biz(client, "Hours Dental", "boss@hoursdental.com")
    s = client.get("/api/settings/hours", headers=h).json()
    assert s["enabled"] and s["now"]["open"] and "until 5:00 PM" in s["now"]["text"]
    assert _ask(client, slug, "Are you open now?")["answer"] == "Yes, we're open now until 5:00 PM."
    clock(MON_8PM)
    closed = "We're closed right now. We'll be back tomorrow at 9:00 AM."
    assert _ask(client, slug, "are you still open?")["answer"] == closed
    clock(FRI_6PM)
    assert "on Monday at 9:00 AM" in _ask(client, slug, "Is the office open?")["answer"]
    clock(CHRISTMAS)
    a = _ask(client, slug, "What time do you close today?")
    assert a["answer"] == "We're closed right now (Christmas). We'll be back on Monday at 9:00 AM." and not a["handoff"]
    # Ordinary questions are answered from the documents as usual, even when closed
    assert "Delta Dental" in _ask(client, slug, "Do you take Delta Dental?")["answer"]


def test_only_whole_open_now_questions():
    yes = ["Are you open now?", "hi, are you open", "What time do you close?", "¿Están abiertos ahora?", "abren hoy"]
    for q in yes:
        assert office.asks_if_open(q), q
    for q in ["Are you open on Saturdays?", "What time do you open on Monday?", "Is the pool open in winter?"]:
        assert not office.asks_if_open(q), q


def test_off_changes_nothing(client, clock):
    h, slug = _biz(client, "Off Hours Dental", "boss@offhours.com", enabled=False)
    clock(MON_8PM)
    cfg = client.get(f"/api/public/{slug}/config").json()
    assert cfg["office"] == {"open": True, "message": ""}
    a = _ask(client, slug, "Are you open now?")
    assert a["answer"] != "Yes, we're open now until 5:00 PM."  # no live answer when office hours are off
    x = client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-off", "From": "+15550300000"}).text
    assert "closed" not in x


def test_chat_after_hours(client, clock):
    h, slug = _biz(client, "Night Dental", "boss@nightdental.com")
    clock(MON_8PM)
    cfg = client.get(f"/api/public/{slug}/config").json()
    assert cfg["office"]["open"] is False and "tomorrow at 9:00 AM" in cfg["office"]["message"]
    a = _ask(client, slug, "Can I get a refund for my crown?")
    assert a["handoff"]
    assert a["after_hours"] == "Our team is away right now and will get back to you tomorrow at 9:00 AM."
    t = client.get(f"/api/tickets/{a['ticket_id']}", headers=h).json()
    assert t["after_hours"] is True
    clock(MON_10AM)
    a = _ask(client, slug, "Can I get a refund for my bridge?")
    assert a["handoff"] and "after_hours" not in a
    assert client.get(f"/api/tickets/{a['ticket_id']}", headers=h).json()["after_hours"] is False


def test_phone_after_hours_takes_a_message(client, clock):
    h, slug = _biz(client, "Phone Hours Dental", "boss@phonehours.com")
    client.patch("/api/settings", json={"handoff_number": "+15550301111"}, headers=h)
    clock(MON_10AM)  # open: transfers to the usual number
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-day", "From": "+15550302222"})
    x = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-day", "SpeechResult": "I need a refund"}).text
    assert "Would you like me to pass you to our team" in x and "<Dial>" not in x  # asks first
    x = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-day", "SpeechResult": "Yes please"}).text
    assert "<Dial>+15550301111</Dial>" in x
    clock(MON_8PM)
    x = client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-night", "From": "+15550302222"}).text
    assert "We're closed right now. We'll be back tomorrow at 9:00 AM." in x
    client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-night", "SpeechResult": "I need a refund"})
    x = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-night", "SpeechResult": "yeah"}).text
    assert "<Dial>" not in x and "will call you back tomorrow at 9:00 AM" in x and "<Hangup/>" in x


def test_phone_after_hours_number(client, clock):
    h, slug = _biz(client, "On Call Dental", "boss@oncall.com", after_hours_number="+1 555 030 9999")
    client.patch("/api/settings", json={"handoff_number": "+15550301111"}, headers=h)
    clock(MON_8PM)
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-oc", "From": "+15550303333"})
    x = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-oc", "SpeechResult": "Can I talk to a person"}).text
    assert "<Dial>+1 555 030 9999</Dial>" in x
    call = client.get("/api/calls", headers=h).json()[0]
    full = client.get(f"/api/calls/{call['id']}", headers=h).json()
    assert any("after-hours number" in t["text"] for t in full["transcript"])


def test_custom_message_and_spanish(client, clock):
    note = "Closed for the night. Leave a message!"
    h, slug = _biz(client, "Custom Hours Dental", "boss@customhours.com", message=note)
    clock(MON_8PM)
    assert client.get(f"/api/public/{slug}/config").json()["office"]["message"] == note
    from app.services import i18n

    assert office.when_text(datetime(2026, 12, 15, 9, 0, tzinfo=NY), "es", MON_8PM) == "mañana a las 09:00"
    assert office.when_text(datetime(2026, 12, 21, 9, 0, tzinfo=NY), "es", FRI_6PM) == "el lunes a las 09:00"
    assert i18n.t("es", "hours_open_until", time="17:00") == "Sí, estamos abiertos ahora hasta las 17:00."


def test_settings_checks(client, clock):
    boss = signup(client, "Bad Hours Co", "boss@badhours.com")
    h = boss["headers"]
    base = {"enabled": True, "timezone": "America/New_York", "hours": WEEKDAYS, "closed": [], "message": ""}
    bad = [
        base | {"timezone": "Mars/Base"},
        base | {"hours": []},
        base | {"hours": [{"day": 0, "start": "17:00", "end": "09:00"}]},
        base | {"closed": [{"from": "2026-12-26", "to": "2026-12-24", "note": ""}]},
        base | {"closed": [{"from": "Christmas", "to": "", "note": ""}]},
        base | {"after_hours_number": "call Bob"},
    ]
    for body in bad:
        r = client.put("/api/settings/hours", json=body, headers=h)
        assert r.status_code in (400, 422), body
    july = {"closed": [{"from": "2026-07-04", "to": "", "note": "July 4"}]}
    r = client.put("/api/settings/hours", json=base | july, headers=h)
    assert r.status_code == 200 and r.json()["closed"] == [{"from": "2026-07-04", "to": "2026-07-04", "note": "July 4"}]
