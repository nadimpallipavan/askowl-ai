"""Small talk is answered like a receptionist would, not searched in the documents or handed off."""

import uuid

import pytest

from app.services import smalltalk
from tests.conftest import signup


@pytest.mark.parametrize(
    "text,kind",
    [
        ("How are you?", "how_are_you"),
        ("hi how are you doing today", "how_are_you"),
        ("Hello!", "greeting"),
        ("Good morning", "greeting"),
        ("Who am I speaking with?", "who"),
        ("What's your name?", "who"),
        ("Are you a robot?", "robot"),
        ("Are you a real person or a bot?", "robot"),
        ("What can you help me with?", "help"),
        ("Thank you so much", "thanks"),
        ("Okay", "ok"),
        ("Hi, how much is HBO?", ""),  # a real question: searched as usual
        ("Can I talk to a real person?", ""),  # a request for a person, not small talk
        ("How are your prices?", ""),
    ],
)
def test_kinds(text, kind):
    assert smalltalk.kind(text) == kind


def test_spanish_kinds():
    assert smalltalk.kind("¿Cómo está usted?", "es") == "how_are_you"
    assert smalltalk.kind("¿Eres un robot?", "es") == "robot"
    assert smalltalk.kind("¿Cuánto cuesta HBO?", "es") == ""


def test_chat_and_calls(client):
    boss = signup(client, "Chatty TV", f"boss-{uuid.uuid4().hex[:8]}@chattytv.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    a = client.post("/api/ask", json={"question": "How are you?"}, headers=h).json()
    assert a["answer"].startswith("I'm doing well") and not a["handoff"] and a["mode"] == "smalltalk"
    a = client.post("/api/ask", json={"question": "Are you a robot?"}, headers=h).json()
    assert "Chatty TV's AI assistant" in a["answer"]

    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-st", "From": "+15125550188"})
    x = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-st", "SpeechResult": "Hi, how are you?"}).text
    assert "I'm doing well, thank you for asking!" in x and "<Gather" in x
    assert "pass you to our team" not in x and "Is there anything else" not in x  # one question, not two


def _tv(client):
    boss = signup(client, "Brainy TV", f"boss-{uuid.uuid4().hex[:8]}@brainytv.com")
    faq = b"# HBO\nHBO costs $15.99 per month.\n\n# Cloud DVR\nEvery plan includes 50 hours of cloud DVR.\n"
    client.post("/api/documents", files={"files": ("faq.md", faq, "text/markdown")}, headers=boss["headers"])
    return boss["headers"]


def test_a_greeting_before_a_question_is_ignored(client):
    h = _tv(client)
    a = client.post("/api/ask", json={"question": "Hi there, how much is HBO?"}, headers=h).json()
    assert "15.99" in a["answer"] and not a["handoff"]


def test_everyday_questions_are_answered_like_a_person_with_ai(client, monkeypatch):
    from app.services import llm

    asked = []

    def fake(system, user, max_tokens=400, **_kw):
        asked.append(system)
        if system.startswith("Rewrite"):
            return user.rsplit("LAST MESSAGE: ", 1)[-1]
        if "virtual assistant (an AI)" in system:
            return "Ha, I wish I could check the weather for you! Is there anything about Brainy TV I can help with?"
        return None

    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "generate", fake)
    h = _tv(client)
    a = client.post("/api/ask", json={"question": "Is it going to rain tomorrow?"}, headers=h).json()
    assert a["answer"].startswith("Ha, I wish") and not a["handoff"] and a["mode"] == "smalltalk+ai"

    # about the business but not in the documents: the team, never a guess (a plain reply is not used)
    a = client.post("/api/ask", json={"question": "Is there a discount on HBO for students?"}, headers=h).json()
    assert a["handoff"] and "Ha, I wish" not in a["answer"]


def test_an_everyday_reply_with_a_made_up_number_is_not_used(client, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "generate", lambda system, user, max_tokens=400, **_kw: "It will be 72 degrees tomorrow!")
    h = _tv(client)
    a = client.post("/api/ask", json={"question": "Is it going to rain tomorrow?"}, headers=h).json()
    assert a["handoff"] and "72" not in a["answer"]


def test_long_personal_question_goes_to_the_ai_even_with_document_words(client, monkeypatch):
    """The user's real call: "...let me know what you do ... tell me about yourself" was passed to the team
    because everyday words also appeared in the documents."""
    from app.services import llm

    monkeypatch.setattr(llm, "is_enabled", lambda: True)

    def fake(system, user, max_tokens=400, **_kw):
        if system.startswith("Rewrite"):
            return user.rsplit("LAST MESSAGE: ", 1)[-1]
        if "virtual assistant (an AI)" in system:
            return "I'm Brainy TV's virtual assistant. I can answer your questions about our TV plans. What's first?"
        return None

    monkeypatch.setattr(llm, "generate", fake)
    boss = signup(client, "Brainy TV", f"boss-{uuid.uuid4().hex[:8]}@brainytv.com")
    faq = b"# About us\nWe answer questions you have about TV plans and know our customers well.\n"
    client.post("/api/documents", files={"files": ("faq.md", faq, "text/markdown")}, headers=boss["headers"])
    q = (
        "Yeah I have many questions let me know what you do and I wanna know about you before going to my "
        "questions can you please tell me about yourself"
    )
    a = client.post("/api/ask", json={"question": q}, headers=boss["headers"]).json()
    assert not a["handoff"] and a["answer"].startswith("I'm Brainy TV's virtual assistant")
