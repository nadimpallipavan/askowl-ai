"""Broad questions ("What are your prices?", "How can I pay?") are answered from the sections about that topic."""

import pytest

from app.services.rag import broad_topic
from tests.conftest import signup

DOC = b"""# Northside Yoga

## About us
Northside Yoga is a small studio for all levels.

## Who can join
Anyone over 16 can join. You need to sign a waiver before your first class.

## Drop-in class
A single drop-in class costs $22.

## Monthly membership
Unlimited classes cost $119 per month. You can pause it once a year.

## Class packs
A pack of 10 classes costs $180 and lasts 6 months.

## Payment options
We accept cards, Apple Pay and cash at the front desk.

## Location and parking
The studio is at 48 Elm Street, second floor. Street parking is free after 6 PM.

## Studio hours
We are open Monday to Friday 6 AM to 9 PM and weekends 8 AM to 2 PM.
"""


@pytest.mark.parametrize(
    ("question", "topic"),
    [
        ("What are your prices?", "price"),
        ("How much do you charge?", "price"),
        ("Tell me about pricing", "price"),
        ("What payment methods do you accept?", "payment"),
        ("How can I pay?", "payment"),
        ("Where are you located?", "location"),
        ("What's your address?", "location"),
        ("Where are they?", "location"),  # "¿Dónde están?" after translation
        ("How much is it?", "price"),
        ("When are you open?", "hours"),
        ("What plans do you have?", "plans"),
        ("What is your phone number?", "contact"),
        # Specific questions keep the normal search
        ("How much is a drop-in class?", None),
        ("Can I pay by card?", None),
        ("Where do I park?", None),
        ("Are you open on Sunday?", None),
        ("What are your delivery charges?", None),
        ("What's the weather like?", None),
    ],
)
def test_topic_only_questions(question, topic):
    assert broad_topic(question) == topic


def _ask(client, slug, q):
    return client.post(f"/api/public/{slug}/ask", json={"question": q}).json()


def test_broad_questions_get_the_topic_sections(client):
    boss = signup(client, "Northside Yoga", "boss@northsideyoga.com")
    slug = boss["org"]["slug"]
    r = client.post("/api/documents", files={"files": ("faq.md", DOC, "text/markdown")}, headers=boss["headers"])
    assert r.status_code == 201, r.text
    # No heading says "price", so every section that states a price is listed, one line each
    a = _ask(client, slug, "What are your prices?")
    assert not a["handoff"]
    for part in ("Drop-in class: A single drop-in class costs $22.", "$119 per month", "$180"):
        assert part in a["answer"]
    assert "waiver" not in a["answer"] and a["answer"].count("\n") == 2
    # A section titled with the topic
    a = _ask(client, slug, "What payment methods do you accept?")
    assert not a["handoff"] and "Apple Pay" in a["answer"]
    a = _ask(client, slug, "Where are you?")
    assert not a["handoff"] and "48 Elm Street" in a["answer"]
    a = _ask(client, slug, "What are your hours?")
    assert not a["handoff"] and "6 AM to 9 PM" in a["answer"]
    # "membership" heading → plans
    a = _ask(client, slug, "What memberships do you have?")
    assert not a["handoff"] and "$119" in a["answer"]
    # Specific questions still work, and topics the documents don't cover are still handed off
    a = _ask(client, slug, "How much is a pack of 10 classes?")
    assert not a["handoff"] and "$180" in a["answer"] and "$22" not in a["answer"]
    assert _ask(client, slug, "What is your phone number?")["handoff"]
