"""The public API (/v1): keys, every endpoint, other businesses' data, plans and limits."""

import pytest

from app.api import v1
from tests.conftest import set_plan, signup

DOC = (
    b"# Prices\nA cleaning and checkup costs $120. Teeth whitening is $350.\n\n"
    b"# Insurance\nWe accept Delta Dental and Aetna.\n"
)


def _biz(client, name, email, plan="early_access"):
    boss = signup(client, name, email, plan=plan)
    h = boss["headers"]
    client.post("/api/documents", files={"files": ("faq.md", DOC, "text/markdown")}, headers=h)
    return boss


def _key(client, h, name="Website"):
    r = client.post("/api/developer/keys", json={"name": name}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(autouse=True)
def _fresh_limits():
    v1.key_limit.clear()


def test_keys_are_shown_once_and_hashed(client):
    boss = _biz(client, "Key Dental", "boss@keydental.com")
    h = boss["headers"]
    made = _key(client, h)
    assert made["key"].startswith("aok_") and len(made["key"]) > 40 and made["prefix"] == made["key"][:8]
    listing = client.get("/api/developer", headers=h).json()
    assert listing["base_url"].endswith("/v1") and listing["included"]
    assert "key" not in listing["keys"][0] and listing["keys"][0]["last_used_at"] is None

    from app.db.models import ApiKey
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        row = db.get(ApiKey, made["id"])
        assert made["key"] not in (row.key_hash, row.prefix)  # only a hash is stored

    key = {"Authorization": f"Bearer {made['key']}"}
    me = client.get("/v1/me", headers=key).json()
    assert me["business"] == "Key Dental" and me["api_version"] == "1"
    assert client.get("/v1/me", headers={"X-API-Key": made["key"]}).status_code == 200
    assert client.get("/api/developer", headers=h).json()["keys"][0]["last_used_at"]

    assert client.delete(f"/api/developer/keys/{made['id']}", headers=h).status_code == 200
    r = client.get("/v1/me", headers=key)
    assert r.status_code == 401 and "API key" in r.json()["detail"]


def test_bad_keys_and_dashboard_tokens_dont_work(client):
    boss = _biz(client, "Nokey Dental", "boss@nokey.com")
    assert client.get("/v1/me").status_code == 401
    assert client.get("/v1/me", headers={"Authorization": "Bearer aok_nope"}).status_code == 401
    assert client.get("/v1/me", headers=boss["headers"]).status_code == 401  # a login token isn't an API key


def test_answers_and_tickets(client):
    boss = _biz(client, "Answer Dental", "boss@answerdental.com")
    key = {"Authorization": f"Bearer {_key(client, boss['headers'])['key']}"}
    a = client.post(
        "/v1/answers", json={"question": "How much is teeth whitening?", "customer": "app-user-7"}, headers=key
    )
    assert a.status_code == 200, a.text
    a = a.json()
    assert not a["handoff"] and "$350" in a["answer"] and a["sources"][0]["source"] == "faq.md"
    t = client.get(f"/v1/tickets/{a['ticket_id']}", headers=key).json()
    assert t["channel"] == "api" and t["status"] == "ai_resolved"

    a = client.post("/v1/answers", json={"question": "Can I get a refund for my crown?"}, headers=key).json()
    assert a["handoff"]
    r = client.post(
        f"/v1/tickets/{a['ticket_id']}/contact", json={"name": "Ana", "contact": "ana@example.com"}, headers=key
    )
    assert r.status_code == 200 and r.json()["contact"] == "ana@example.com"
    r = client.post(f"/v1/tickets/{a['ticket_id']}/contact", json={"contact": "not a contact"}, headers=key)
    assert r.status_code == 400
    waiting = client.get("/v1/tickets?status=handoff", headers=key).json()["tickets"]
    assert [x["id"] for x in waiting] == [a["ticket_id"]]
    # It shows in the dashboard like any other ticket
    assert client.get(f"/api/tickets/{a['ticket_id']}", headers=boss["headers"]).json()["channel"] == "api"


def test_booking(client):
    boss = _biz(client, "Api Book Dental", "boss@apibookdental.com")
    h = boss["headers"]
    key = {"Authorization": f"Bearer {_key(client, h)['key']}"}
    assert client.get("/v1/services", headers=key).json()["booking_on"] is False
    hours = [{"day": d, "start": "09:00", "end": "17:00"} for d in range(7)]
    client.put("/api/booking/settings", json={"enabled": True, "timezone": "America/New_York", "hours": hours,
                                              "min_notice_hours": 0, "days_ahead": 30}, headers=h)  # fmt: skip
    sid = client.post("/api/booking/services", json={"name": "Cleaning", "duration_minutes": 60}, headers=h).json()[
        "id"
    ]
    svc = client.get("/v1/services", headers=key).json()
    assert svc["booking_on"] and svc["services"][0]["id"] == sid
    days = client.get(f"/v1/availability?service_id={sid}&days=7", headers=key).json()["days"]
    slot = next(d for d in days if d["slots"])["slots"][0]["start"]
    body = {"service_id": sid, "start": slot, "name": "Ana", "contact": "ana@example.com"}
    r = client.post("/v1/appointments", json=body, headers=key)
    assert r.status_code == 201 and r.json()["channel"] == "api" and r.json()["status"] == "booked"
    appt = r.json()["id"]
    assert client.post("/v1/appointments", json=body, headers=key).status_code == 400  # never double-booked
    assert [x["id"] for x in client.get("/v1/appointments", headers=key).json()["appointments"]] == [appt]
    assert client.delete(f"/v1/appointments/{appt}", headers=key).json()["status"] == "cancelled"
    assert client.get("/v1/appointments?scope=cancelled", headers=key).json()["appointments"][0]["id"] == appt
    assert client.get("/v1/availability?service_id=999999", headers=key).status_code == 404


def test_knowledge(client):
    boss = _biz(client, "Learn Dental", "boss@learndental.com")
    key = {"Authorization": f"Bearer {_key(client, boss['headers'])['key']}"}
    r = client.post(
        "/v1/knowledge",
        json={"title": "Parking", "text": "## Parking\nFree parking is behind the building on Oak Street."},
        headers=key,
    )
    assert r.status_code == 201 and r.json()["sections"] >= 1
    doc = r.json()["id"]
    a = client.post("/v1/answers", json={"question": "Where can I park?"}, headers=key).json()
    assert "Oak Street" in a["answer"]
    assert any(d["id"] == doc for d in client.get("/v1/knowledge", headers=key).json()["documents"])
    assert client.delete(f"/v1/knowledge/{doc}", headers=key).json() == {"deleted": doc}
    assert client.delete(f"/v1/knowledge/{doc}", headers=key).status_code == 404


def test_calls(client):
    boss = _biz(client, "Call Dental", "boss@calldental.com")
    slug = boss["org"]["slug"]
    key = {"Authorization": f"Bearer {_key(client, boss['headers'])['key']}"}
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-api", "From": "+15550500000"})
    client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-api", "SpeechResult": "Do you take Aetna?"})
    calls = client.get("/v1/calls", headers=key).json()["calls"]
    assert len(calls) == 1 and calls[0]["caller"] == "+15550500000"
    full = client.get(f"/v1/calls/{calls[0]['id']}", headers=key).json()
    assert any(t["speaker"] == "caller" and "Aetna" in t["text"] for t in full["transcript"])


def test_businesses_are_kept_apart(client):
    a = _biz(client, "Apart One", "boss@apart1.com")
    b = _biz(client, "Apart Two", "boss@apart2.com")
    ka = {"Authorization": f"Bearer {_key(client, a['headers'])['key']}"}
    kb = {"Authorization": f"Bearer {_key(client, b['headers'])['key']}"}
    t = client.post("/v1/answers", json={"question": "Do you take Aetna?"}, headers=ka).json()["ticket_id"]
    doc = client.get("/v1/knowledge", headers=ka).json()["documents"][0]["id"]
    assert client.get(f"/v1/tickets/{t}", headers=kb).status_code == 404
    assert client.post(f"/v1/tickets/{t}/contact", json={"contact": "x@y.com"}, headers=kb).status_code == 404
    assert client.delete(f"/v1/knowledge/{doc}", headers=kb).status_code == 404
    assert client.get("/v1/tickets", headers=kb).json()["tickets"] == []
    key_a = client.get("/api/developer", headers=a["headers"]).json()["keys"][0]["id"]
    assert client.delete(f"/api/developer/keys/{key_a}", headers=b["headers"]).status_code == 404


def test_plans_and_limits(client, monkeypatch):
    boss = _biz(client, "Plan Api Dental", "boss@planapi.com", plan="starter")
    h, slug = boss["headers"], boss["org"]["slug"]
    set_plan(slug, "growth", subscription_status="active")
    key = {"Authorization": f"Bearer {_key(client, h)['key']}"}
    set_plan(slug, "starter", subscription_status="active")
    r = client.get("/v1/me", headers=key)
    assert r.status_code == 402 and "Growth" in r.json()["detail"]
    r = client.post("/api/developer/keys", json={"name": "Another"}, headers=h)
    assert r.status_code == 402
    assert client.get("/api/developer", headers=h).json()["included"] is False
    set_plan(slug, "pro", subscription_status="active")
    monkeypatch.setattr(v1, "key_limit", v1.Limiter(3, 60))
    codes = [client.get("/v1/me", headers=key).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_paused_assistant_and_agents(client, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.core import config

    boss = _biz(client, "Paused Api Dental", "boss@pausedapi.com", plan="trial")
    h, slug = boss["headers"], boss["org"]["slug"]
    key = {"Authorization": f"Bearer {_key(client, h)['key']}"}
    set_plan(slug, "trial", trial_ends_at=datetime.now(UTC) - timedelta(hours=1))
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    r = client.post("/v1/answers", json={"question": "hi"}, headers=key)
    assert r.status_code == 403 and "isn't answering" in r.json()["detail"]
    # Agents can't see or make keys
    inv = client.post("/api/team/invites", json={"email": "agent@pausedapi.com", "role": "agent"}, headers=h).json()
    token = inv["link"].split("#invite=")[1]
    j = client.post(f"/api/invites/{token}/accept", json={"name": "Agent", "password": "agent-pass-123"}).json()
    agent = {"Authorization": f"Bearer {j['token']}"}
    assert client.get("/api/developer", headers=agent).status_code == 403
    assert client.post("/api/developer/keys", json={"name": "x"}, headers=agent).status_code in (402, 403)


def test_public_spec_lists_only_the_api(client):
    spec = client.get("/v1/openapi.json").json()
    paths = set(spec["paths"])
    assert "/answers" in paths and "/appointments" in paths and "/knowledge" in paths
    assert not any(p.startswith("/api") or p.startswith("/voice") for p in paths)
    assert spec["info"]["title"] == "AskOwl API"


def test_conversations_remember_follow_ups(client, monkeypatch):
    from app.services import rag

    boss = _biz(client, "Convo Dental", "boss@apiconvodental.com")
    key = {"Authorization": f"Bearer {_key(client, boss['headers'])['key']}"}
    seen = []
    real = rag.answer

    def spy(db, org, question, lang="en", channel="chat", history=None, team=False):
        seen.append(list(history or []))
        return real(db, org, question, lang, channel, history, team)

    monkeypatch.setattr(rag, "answer", spy)
    first = client.post("/v1/answers", json={"question": "How much is teeth whitening?", "customer": "u-9"},
                        headers=key).json()  # fmt: skip
    cid = first["conversation_id"]
    assert cid and "$350" in first["answer"] and first["sources"]
    second = client.post("/v1/answers", json={"question": "and do you take Aetna?", "conversation_id": cid},
                         headers=key).json()  # fmt: skip
    assert second["conversation_id"] == cid
    # The second question was answered knowing the first one and its answer
    assert seen[0] == [] and ("customer", "How much is teeth whitening?") in seen[1]
    assert any(role == "assistant" and "$350" in text for role, text in seen[1])

    convo = client.get(f"/v1/conversations/{cid}", headers=key).json()
    assert [m["sender"] for m in convo["messages"]][:4] == ["visitor", "ai", "visitor", "ai"]
    t = client.get(f"/v1/tickets/{first['ticket_id']}", headers=key).json()
    assert t["channel"] == "api"

    # Card numbers never reach AskOwl's records
    r = client.post("/v1/answers", json={"question": "pay with 4242 4242 4242 4242", "conversation_id": cid},
                    headers=key).json()  # fmt: skip
    assert r["private_removed"]
    assert "4242 4242" not in str(client.get(f"/v1/conversations/{cid}", headers=key).json())

    # Another business can't see or continue it
    other = _biz(client, "Other Dental", "boss@apiotherdental.com")
    okey = {"Authorization": f"Bearer {_key(client, other['headers'])['key']}"}
    assert client.get(f"/v1/conversations/{cid}", headers=okey).status_code == 404
    assert client.post("/v1/answers", json={"question": "hi", "conversation_id": cid}, headers=okey).status_code == 404

    assert client.post(f"/v1/conversations/{cid}/end", headers=key).json()["status"] == "ended"
    r = client.post("/v1/answers", json={"question": "hello?", "conversation_id": cid}, headers=key)
    assert r.status_code == 409


def test_team_replies_reach_the_app(client):
    from app.services import webhooks

    boss = _biz(client, "Api Reply Dental", "boss@apireplydental.com")
    h = boss["headers"]
    key = {"Authorization": f"Bearer {_key(client, h)['key']}"}
    a = client.post("/v1/answers", json={"question": "Can I get a refund for my crown?"}, headers=key).json()
    assert a["handoff"]
    cid = a["conversation_id"]
    sent = []
    real_emit = webhooks.emit
    webhooks.emit = lambda db, org_id, event, data: sent.append((event, data)) or 1
    try:
        assert client.post(f"/api/chats/{cid}/join", headers=h).status_code in (200, 201)
        r = client.post(f"/api/chats/{cid}/reply", json={"text": "Yes, within 30 days."}, headers=h)
        assert r.status_code == 201
    finally:
        webhooks.emit = real_emit
    msg = [d for e, d in sent if e == "conversation.message"]
    assert msg and msg[0]["text"] == "Yes, within 30 days." and msg[0]["conversation_id"] == cid
    # While a person is in the conversation, AskOwl stays quiet
    r = client.post("/v1/answers", json={"question": "thanks, and for fillings?", "conversation_id": cid},
                    headers=key).json()  # fmt: skip
    assert r["human"] and r["answer"] is None
    new = client.get(f"/v1/conversations/{cid}", headers=key).json()
    assert new["status"] == "with_team" and any(m["sender"] == "agent" for m in new["messages"])
