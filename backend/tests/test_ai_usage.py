"""AI use is counted per business, priced for HQ, and capped by plan (fair use): over the cap the assistant
keeps answering from the documents."""

import json
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from app.core import config
from app.db.models import Organization
from app.db.session import SessionLocal
from app.services import hq, llm, plans, rag, usage
from tests.conftest import signup

FAQ = b"# HBO\nHBO costs $15.99 per month and is on channels 501 to 506.\n"


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


@pytest.fixture
def claude(monkeypatch):
    """Claude on, answering like the real API does (with token counts)."""
    monkeypatch.setattr(config, "LLM_PROVIDER", "anthropic")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")

    def post(url, headers=None, json=None, timeout=None):
        system = json["system"]
        text = (
            json["messages"][0]["content"].rsplit("LAST MESSAGE: ", 1)[-1]
            if system.startswith("Rewrite")
            else ("HBO is $15.99 a month.")
        )
        tokens = {"input_tokens": 1500, "output_tokens": 100}
        return FakeResponse({"content": [{"type": "text", "text": text}], "usage": tokens})

    @contextmanager
    def stream(method, url, timeout=None, **req):
        events = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 1500, "output_tokens": 1}}},
            {"type": "content_block_delta", "delta": {"text": "HBO is $15.99 a month. "}},
            {"type": "content_block_delta", "delta": {"text": "It's on channels 501 to 506."}},
            {"type": "message_delta", "usage": {"output_tokens": 100}},
        ]

        class R:
            def raise_for_status(self):
                pass

            def iter_lines(self):
                for e in events:
                    yield "data: " + json_dumps(e)

        yield R()

    json_dumps = json.dumps
    monkeypatch.setattr(llm.httpx, "post", post)
    monkeypatch.setattr(llm.httpx, "stream", stream)


def _biz(client):
    """A business on its free trial (like every new sign-up when payments are on)."""
    boss = signup(client, "Metered TV", f"boss-{uuid.uuid4().hex[:8]}@meteredtv.com")
    client.post("/api/documents", files={"files": ("faq.md", FAQ, "text/markdown")}, headers=boss["headers"])
    with SessionLocal() as db:
        org = db.get(Organization, boss["org"]["id"])
        org.plan, org.trial_ends_at = "trial", datetime.now(UTC) + timedelta(days=14)
        db.commit()
    return boss["headers"], boss["org"]["id"]


def test_each_ai_reply_is_counted_and_priced(client, claude):
    h, org_id = _biz(client)
    for _ in range(2):
        a = client.post("/api/ask", json={"question": "How much is HBO?"}, headers=h).json()
        assert a["mode"].endswith("+ai") and "15.99" in a["answer"]
    u = client.get("/api/billing", headers=h).json()["usage"]
    assert u["ai_replies"] == 2 and u["ai_replies_limit"] == plans.TRIAL["ai"] and not u["ai_over"]
    with SessionLocal() as db:
        month = usage.this_month(db, org_id)
    assert month["input_tokens"] == 3000 and month["output_tokens"] == 200
    assert month["cost"] == pytest.approx(2 * (1500 * 0.10 + 100 * 0.50) / 1_000_000)


def test_streamed_phone_answers_are_counted(client, claude):
    _, org_id = _biz(client)
    spoken = []
    with SessionLocal() as db:
        org = db.get(Organization, org_id)
        a = rag.answer_stream(db, org, "How much is HBO?", spoken.append)
        month = usage.this_month(db, org_id)
    assert spoken[0] == "HBO is $15.99 a month." and a.mode.endswith("+ai")
    assert month["calls"] == 1 and month["input_tokens"] == 1500 and month["output_tokens"] == 100


def test_over_the_cap_answers_come_from_the_documents(client, claude, monkeypatch):
    monkeypatch.setitem(plans.TRIAL, "ai", 2)
    h, _ = _biz(client)
    modes = [client.post("/api/ask", json={"question": "How much is HBO?"}, headers=h).json() for _ in range(3)]
    assert [m["mode"].endswith("+ai") for m in modes] == [True, True, False]
    assert "15.99" in modes[2]["answer"] and not modes[2]["handoff"]  # still answered, word for word
    u = client.get("/api/billing", headers=h).json()["usage"]
    assert u["ai_replies"] == 2 and u["ai_over"]


def test_hq_shows_cost_and_flags_expensive_businesses(client, claude, monkeypatch):
    h, org_id = _biz(client)
    client.post("/api/ask", json={"question": "How much is HBO?"}, headers=h)
    monkeypatch.setattr(config, "AI_COST_ALERT", 0.0001)
    with SessionLocal() as db:
        row = next(r for r in hq.businesses(db) if r["id"] == org_id)
        s = hq.summary(db)
    assert row["ai_replies_month"] == 1 and row["ai_limit"] == plans.TRIAL["ai"]
    assert row["cost_month"] >= row["ai_cost_month"] >= 0
    assert s["ai_replies_month"] >= 1
    flagged = hq.attention([row], datetime.now(UTC))
    assert flagged and flagged[0]["reason"].startswith("AI cost") and "1 AI reply." in flagged[0]["hint"]


def test_without_a_business_nothing_is_counted_and_no_key_means_no_ai(client, monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "none")
    h, org_id = _biz(client)
    a = client.post("/api/ask", json={"question": "How much is HBO?"}, headers=h).json()
    assert not a["mode"].endswith("+ai")
    with SessionLocal() as db:
        assert usage.this_month(db, org_id)["calls"] == 0
