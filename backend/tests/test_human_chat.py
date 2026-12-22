"""The chat talks like a good receptionist (found by testing the live AI with real-style messages)."""

from app.services import actions, llm, rag
from tests.conftest import signup

BAKERY = """# Custom cakes
Custom birthday cakes start at $45 and need 3 days notice. We can write a name on any cake for free.

# Delivery
We deliver within 5 miles for $6. Orders over $60 are delivered free.
"""


_n = [0]


def _bakery(client):
    _n[0] += 1
    boss = signup(client, f"Crumb Bakery {_n[0]}", f"boss{_n[0]}@crumbbakery{_n[0]}.com")
    h = boss["headers"]
    client.post("/api/documents", headers=h, files={"files": ("faq.md", BAKERY.encode(), "text/markdown")})
    return boss["org"]["slug"], h


def _ai(monkeypatch, reply):
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "generate", lambda system, user, max_tokens=400, **_kw: (
        user.rsplit("LAST MESSAGE: ", 1)[-1] if system.startswith("Rewrite") else reply(system, user)))


def test_the_code_word_unknown_never_reaches_a_customer(client, monkeypatch):
    slug, _ = _bakery(client)
    _ai(monkeypatch, lambda s, u: "I'm sorry, I don't have information about vegan cakes. UNKNOWN")
    a = client.post(f"/api/public/{slug}/ask", json={"question": "do you have vegan cakes?", "visitor_id": "v1"}).json()
    assert "UNKNOWN" not in a["answer"] and a["handoff"] is True


def test_partial_answer_shares_facts_then_passes_to_the_team(client, monkeypatch):
    slug, _ = _bakery(client)
    _ai(monkeypatch, lambda s, u: "Custom birthday cakes start at $45 and need 3 days notice.\nHANDOFF")
    q = {"question": "I need a birthday cake for Friday for 20 people", "visitor_id": "v2"}
    a = client.post(f"/api/public/{slug}/ask", json=q).json()
    assert a["handoff"] is True and "$45" in a["answer"] and "HANDOFF" not in a["answer"]
    assert "our team" in a["answer"]
    # a second detail in the same conversation: no repeated hand-off speech
    q2 = {"question": "chocolate if possible", "visitor_id": "v2", "chat_id": a["chat_id"]}
    b = client.post(f"/api/public/{slug}/ask", json=q2, headers={"X-Chat-Key": a["chat_key"]}).json()
    assert b["handoff"] is True and "I've passed your message" not in b["answer"]
    assert "added that for the team" in b["answer"] or "added that" in b["answer"]


def test_complaints_get_an_apology_and_a_person(client):
    slug, _ = _bakery(client)
    for msg in ("my order was late and the cake was damaged. really disappointed",
                "this is ridiculous, nobody answered my call yesterday", "you guys are useless"):
        a = client.post(f"/api/public/{slug}/ask", json={"question": msg, "visitor_id": "v3" + msg[:3]}).json()
        assert a["handoff"] is True and "sorry" in a["answer"].lower(), msg
    assert rag.complaint("estoy muy decepcionado") and not rag.complaint("how much is a cake?")


def test_order_lookup_only_for_looking_something_up(client):
    slug, h = _bakery(client)
    a = actions.CustomAction(name="Order status", keywords="order,delivery", input_label="order number",
                             input_kind="code", url="https://example.com/{input}")
    assert actions.matches(a, "where is my order?")
    assert actions.matches(a, "status of order A1234")
    for msg in ("can i order a cake for tomorrow", "delivery to 3 miles, order is $70, how much?",
                "my order was late and the cake was damaged", "I want to place an order"):
        assert not actions.matches(a, msg), msg
