"""Fixes from a real test call: one-# topics kept apart, short follow-ups, "two"/"too", ask before handing off."""

import uuid

from app.services import ingest, voice
from tests.conftest import signup

FAQ = b"""# HBO
HBO costs $15.99 per month and is on channels 501 to 506.

# Cloud DVR
Every plan includes 50 hours of cloud DVR.

# Payment
We accept Visa, Mastercard and PayPal.
"""


def test_each_top_heading_is_its_own_section():
    pieces = ingest.chunk("faq.md", FAQ.decode())
    assert [p.heading for p in pieces] == ["faq > HBO", "faq > Cloud DVR", "faq > Payment"]
    single = ingest.chunk("guide.md", "# Dental guide\n\n## Cleaning\nA cleaning is $90.\n\n## Whitening\n$250.")
    assert [p.heading for p in single] == ["Dental guide > Cleaning", "Dental guide > Whitening"]


def test_speech_two_means_too_at_the_end():
    assert voice.heard("Does it come with DVR two?") == "Does it come with DVR too?"
    assert voice.heard("A table for two") == "A table for two"
    assert voice.heard("Do you have two?") == "Do you have two?"


def _call(client):
    boss = signup(client, "Fix TV", f"boss-{uuid.uuid4().hex[:8]}@fixtv.com")
    client.post("/api/documents", files={"files": ("faq.md", FAQ, "text/markdown")}, headers=boss["headers"])
    slug, sid = boss["org"]["slug"], "CA-fix-" + uuid.uuid4().hex[:8]
    client.post(f"/voice/{slug}/incoming", data={"CallSid": sid, "From": "+15125550199"})
    return lambda said: client.post(f"/voice/{slug}/respond", data={"CallSid": sid, "SpeechResult": said}).text


def test_short_follow_up_finds_the_section_by_its_heading(client):
    say = _call(client)
    assert "15.99" in say("How much is HBO?")
    assert "50 hours" in say("Does it come with DVR two?")


def test_not_sure_asks_first_and_no_keeps_talking(client):
    say = _call(client)
    x = say("Do you sell pizza?")
    assert "Would you like me to pass you to our team" in x and "<Hangup/>" not in x.split("</Gather>")[0]
    x = say("No thanks")
    assert "What else can I help you with?" in x
    assert "15.99" in say("How much is HBO?")


def test_asking_for_a_person_goes_straight_through(client):
    say = _call(client)
    x = say("I need to speak to a real person")
    assert "pass you to our team" not in x and "ticket number" in x
