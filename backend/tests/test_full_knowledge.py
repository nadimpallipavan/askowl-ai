"""Full knowledge: for a business with a modest amount of information, the AI reads all of it for every
question, instead of the 3 sections a search picked."""

import io
import uuid

import pytest

from app.core import config
from app.services import llm, rag
from tests.conftest import signup

DOC = (b"# Bella Bakery\n\n## How to order online\nCreate an account at https://bella.example/signup and pick a "
       b"cake.\n\n## Custom cakes\nCustom cakes start at $45 and need 3 days notice.\n\n## Hours\nOpen 7am to 3pm, "
       b"Tuesday to Sunday.\n")  # fmt: skip


@pytest.fixture
def claude(monkeypatch):
    seen = []

    def fake(system, user, max_tokens=400, smart=False, cache=False):
        seen.append({"system": system, "user": user, "cache": cache})
        q = user.rsplit("CUSTOMER: ", 1)[-1].lower()
        if "egister" in q:  # a typo no search would match: the AI read everything and understood
            return "Create an account at https://bella.example/signup, then pick your cake."
        if "wedding" in q:
            return "Custom cakes start at $45 and need 3 days notice.\nHANDOFF"
        if "car parts" in q:
            return "OFFTOPIC: We're a bakery, so we don't sell car parts. I can help with cakes and hours."
        if "discount" in q:
            return "UNKNOWN"
        if "cheap" in q:
            return "Cakes are only $9 today."  # a made-up price: never shown
        return "We're open 7am to 3pm, Tuesday to Sunday."

    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "generate", fake)
    monkeypatch.setattr(config, "FULL_KB_CHARS", 80000)
    return seen


def _biz(client):
    b = signup(client, "Bella Bakery", f"owner-{uuid.uuid4().hex[:8]}@bellafull.com", plan="trial")
    client.post("/api/documents", headers=b["headers"], files={"files": ("bella.md", io.BytesIO(DOC), "text/markdown")})
    return b["org"]["slug"]


def _ask(client, slug, q, **extra):
    return client.post(f"/api/public/{slug}/ask", json={"question": q, **extra}).json()


def test_the_ai_reads_everything_and_understands_typos(client, claude):
    slug = _biz(client)
    a = _ask(client, slug, "how can i egister")
    assert not a["handoff"] and "bella.example/signup" in a["answer"]
    sent = claude[-1]
    assert "KNOWLEDGE:" in sent["system"] and "Custom cakes start at $45" in sent["system"] and sent["cache"]


def test_partial_unknown_and_unrelated(client, claude):
    slug = _biz(client)
    partial = _ask(client, slug, "can you make a wedding cake for 200 people?")
    assert partial["handoff"] and "$45" in partial["answer"] and "team" in partial["answer"]
    assert _ask(client, slug, "is there a student discount?")["handoff"]
    off = _ask(client, slug, "do you sell car parts?")
    assert not off["handoff"] and "bakery" in off["answer"] and "OFFTOPIC" not in off["answer"]


def test_a_made_up_number_is_never_shown(client, claude):
    slug = _biz(client)
    a = _ask(client, slug, "anything cheap?")
    assert "$9" not in a["answer"]  # not in the knowledge: the search route answers instead


def test_big_knowledge_uses_the_search(client, claude, monkeypatch):
    monkeypatch.setattr(config, "FULL_KB_CHARS", 50)  # this business's information is bigger than that
    slug = _biz(client)
    _ask(client, slug, "what are your hours?")
    assert all("KNOWLEDGE:" not in c["system"] for c in claude)


def test_spanish_is_answered_in_spanish(client, claude):
    slug = _biz(client)
    org = type("O", (), {"name": "Bella Bakery", "ai_tone": "friendly"})()
    a = rag._full_answer(org, _index_for(slug), "¿a qué hora abren?", "chat", [], lang="es")
    assert a is not None and a.lang == "es" and "Always reply in Spanish" in claude[-1]["system"]


def _index_for(slug):
    from sqlalchemy import select

    from app.db.models import Organization
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        org = db.scalar(select(Organization).where(Organization.slug == slug))
        return rag.get_index(db, org)
