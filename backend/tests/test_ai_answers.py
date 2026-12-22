"""Natural answers written by the AI from the business's documents, with guards (stand-in for Claude)."""

import pytest

from app.services import llm, rag
from tests.conftest import signup

DOC = b"""# HBO
HBO costs $15.99 per month and is on channels 501 to 506.

# Cloud DVR
Every plan includes 50 hours of cloud DVR. Upgrading to 200 hours costs $5 per month.

# Support hours
Support is open every day from 8 AM to 10 PM.
"""


class FakeClaude:
    def __init__(self):
        self.calls = []
        self.reply = None  # set per test: str, or a function(system, user) -> str

    def __call__(self, system, user, max_tokens=400, **_kw):
        self.calls.append((system, user))
        if system.startswith("Rewrite"):
            return "Does the HBO package include cloud DVR?" if "DVR" in user else user.rsplit("LAST MESSAGE: ", 1)[-1]
        return self.reply(system, user) if callable(self.reply) else self.reply


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "generate", fake)
    return fake


@pytest.fixture
def biz(client):
    import uuid

    boss = signup(client, "Smart TV Co", f"boss-{uuid.uuid4().hex[:8]}@smarttv.com")
    r = client.post("/api/documents", files={"files": ("faq.md", DOC, "text/markdown")}, headers=boss["headers"])
    assert r.status_code == 201, r.text
    return boss


def test_numbers_guard():
    ctx = "HBO costs $15.99 per month. Open 8 AM to 10 PM. Call 555-0100."
    assert rag.grounded("HBO is $15.99 a month.", ctx)
    assert rag.grounded("We're open from 8 to 10 every day, and it takes one or two steps.", ctx)
    assert not rag.grounded("HBO is $12.99 a month.", ctx)  # a made-up price
    assert not rag.grounded("Call us on 555-0199.", ctx)  # a made-up phone number


def test_written_answers_are_used(client, biz, claude):
    claude.reply = "HBO is $15.99 a month, and you'll find it on channels 501 to 506."
    a = client.post("/api/ask", json={"question": "How much is HBO?"}, headers=biz["headers"]).json()
    assert a["answer"] == claude.reply and a["mode"].endswith("+ai") and not a["handoff"]
    system, user = claude.calls[-1]
    assert "Smart TV Co" in system and "website chat" in system and "HBO costs $15.99" in user


def test_made_up_numbers_fall_back_to_the_document(client, biz, claude):
    claude.reply = "HBO is only $9.99 this month!"
    a = client.post("/api/ask", json={"question": "How much is HBO?"}, headers=biz["headers"]).json()
    assert "$15.99" in a["answer"] and "9.99" not in a["answer"] and not a["mode"].endswith("+ai")


def test_unknown_hands_off(client, biz, claude):
    claude.reply = "UNKNOWN"
    a = client.post("/api/ask", json={"question": "How much is HBO?"}, headers=biz["headers"]).json()
    assert a["handoff"]


def test_follow_ups_are_understood(biz, claude):
    from app.db.models import Organization
    from app.db.session import SessionLocal

    claude.reply = "Yes, every plan includes 50 hours of cloud DVR."
    with SessionLocal() as db:
        org = db.query(Organization).filter(Organization.slug == biz["org"]["slug"]).one()
        history = [("customer", "How much is HBO?"), ("assistant", "HBO is $15.99 a month.")]
        a = rag.answer(db, org, "Does it come with DVR too?", history=history)
    rewrite, write = claude.calls[-2], claude.calls[-1]
    assert rewrite[0].startswith("Rewrite") and "How much is HBO?" in rewrite[1]
    assert "Does the HBO package include cloud DVR?" in write[1] and "CONVERSATION SO FAR" in write[1]
    assert "50 hours" in a.answer and not a.handoff


def test_phone_answers_are_spoken_style(client, biz, claude):
    claude.reply = "**HBO** is $15.99 a month.\n- Channels 501 to 506"
    slug = biz["org"]["slug"]
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-ai-1", "From": "+15125550111"})
    r = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-ai-1", "SpeechResult": "How much is HBO?"})
    assert "HBO is $15.99 a month. Channels 501 to 506" in r.text and "**" not in r.text
    assert "SPOKEN on a phone call" in claude.calls[-1][0]


def test_chat_follow_ups_get_the_conversation(client, biz, claude):
    slug = biz["org"]["slug"]
    claude.reply = "HBO is $15.99 a month."
    first = client.post(f"/api/public/{slug}/ask", json={"question": "How much is HBO?"}).json()
    claude.reply = "Yes, every plan includes 50 hours of cloud DVR."
    key = {"x-chat-key": first["chat_key"]}
    second = client.post(
        f"/api/public/{slug}/ask",
        json={"question": "Does it come with DVR too?", "chat_id": first["chat_id"]},
        headers=key,
    ).json()
    assert "50 hours" in second["answer"]
    rewrite = [c for c in claude.calls if c[0].startswith("Rewrite")][-1]
    assert "How much is HBO?" in rewrite[1] and "HBO is $15.99 a month." in rewrite[1]


def test_saying_espanol_switches_the_call(client, monkeypatch):
    from app.services import voice

    boss = signup(client, "Bilingual Co", "boss@bilingualco.com")
    slug = boss["org"]["slug"]
    monkeypatch.setattr(voice, "spanish_on", lambda org: True)
    r = client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-es-1", "From": "+15125550112"})
    assert "diga español" in r.text
    r = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-es-1", "SpeechResult": "Español."})
    assert 'language="es-US"' in r.text
    assert voice._says_spanish("spanish please") and not voice._says_spanish("Do you speak Spanish at the office?")
