"""Bigger bets: any language, AI tone, photos and PDFs in chat, WhatsApp/Messenger/Instagram, custom actions."""

import hashlib
import hmac
import json
import uuid

import httpx
import pytest

from app.core import config
from app.services import actions, channels, llm, webhooks
from tests.conftest import signup

DOC = b"""# HBO
HBO costs $15.99 per month and is on channels 501 to 506.

# Support hours
Support is open every day from 8 AM to 10 PM.
"""
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.4\n%fake test pdf\n"


class FakeClaude:
    def __init__(self):
        self.calls = []

    def __call__(self, system, user, max_tokens=400, **_kw):
        self.calls.append((system, user))
        if system.startswith("Rewrite"):
            return user.rsplit("LAST MESSAGE: ", 1)[-1]
        if system.startswith("Translate the user's text from French to English"):
            return "How much does HBO cost?"
        if system.startswith("Translate the user's text from English to French"):
            return "[fr] " + user
        if "Always reply in French" in system:
            return "HBO coûte $15.99 par mois."
        if "looked up the customer's" in system:
            return "Your order A-1234 has shipped and arrives Friday."
        return "HBO costs $15.99 per month."


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "generate", fake)
    return fake


def _biz(client, name):
    boss = signup(client, name, f"boss-{uuid.uuid4().hex[:8]}@example.com")
    r = client.post("/api/documents", files={"files": ("faq.md", DOC, "text/markdown")}, headers=boss["headers"])
    assert r.status_code == 201, r.text
    return boss, boss["org"]["slug"]


def _ask(client, slug, text, chat=None):
    headers = {"X-Chat-Key": chat["chat_key"]} if chat else {}
    body = {"question": text} | ({"chat_id": chat["chat_id"]} if chat else {})
    r = client.post(f"/api/public/{slug}/ask", json=body, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    if chat:
        out.setdefault("chat_key", chat["chat_key"])
    return out


# ---------------- Languages and tone ----------------
def test_answers_in_the_customers_language(client, claude):
    boss, slug = _biz(client, "Polyglot TV")
    # Off by default: French gets the English path.
    assert _ask(client, slug, "Combien coûte HBO ?")["lang"] == "en"

    r = client.patch("/api/settings", json={"any_language": True}, headers=boss["headers"])
    assert r.status_code == 200 and r.json()["any_language"] is True
    out = _ask(client, slug, "Combien coûte HBO ?")
    assert out["lang"] == "fr"
    assert out["answer"] == "HBO coûte $15.99 par mois."
    # A short unclear follow-up keeps French.
    follow = _ask(client, slug, "ok", out)
    assert follow["lang"] == "fr"


def test_any_language_needs_the_ai(client, monkeypatch):
    boss, _slug = _biz(client, "No AI TV")
    monkeypatch.setattr(llm, "is_enabled", lambda: False)
    r = client.patch("/api/settings", json={"any_language": True}, headers=boss["headers"])
    assert r.status_code == 400


def test_tone_setting_reaches_the_ai(client, claude):
    boss, slug = _biz(client, "Tone TV")
    assert client.patch("/api/settings", json={"ai_tone": "professional"}, headers=boss["headers"]).status_code == 200
    assert client.get("/api/settings", headers=boss["headers"]).json()["ai_tone"] == "professional"
    _ask(client, slug, "How much is HBO?")
    assert any("polite, calm and professional" in s for s, _u in claude.calls)
    assert client.patch("/api/settings", json={"ai_tone": "rude"}, headers=boss["headers"]).status_code == 422


# ---------------- Photos and PDFs ----------------
def test_photos_and_pdfs_in_the_chat(client):
    boss, slug = _biz(client, "Files Repair")
    chat = _ask(client, slug, "My screen is cracked")
    url = f"/api/public/{slug}/chats/{chat['chat_id']}/files"
    key = {"X-Chat-Key": chat["chat_key"]}

    # Only real images and PDFs, whatever the name says; and only with the chat's key.
    bad = client.post(url, files={"file": ("photo.png", b"<svg onload=alert(1)>", "image/png")}, headers=key)
    assert bad.status_code == 400
    assert client.post(url, files={"file": ("a.png", PNG, "image/png")}).status_code == 404

    sent = client.post(url, files={"file": ("../../crack shot.PNG", PNG, "image/png")}, headers=key)
    assert sent.status_code == 201, sent.text
    body = sent.json()
    assert body["file"]["name"] == "crack shot.png" and body["file"]["image"] is True
    assert "passed it to our team" in body["answer"]

    # The team sees it (the chat now waits for them) and can open it safely.
    state = client.get(f"/api/chats/{chat['chat_id']}", headers=boss["headers"]).json()
    assert state["status"] == "waiting"
    photo = [m for m in state["messages"] if m.get("file")][0]["file"]
    got = client.get("/api/files/" + photo["url"].rsplit("/", 1)[1])
    assert got.status_code == 200 and got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff" and "sandbox" in got.headers["content-security-policy"]
    assert client.get("/api/files/not-a-real-token").status_code == 404

    # The person in the chat sends a PDF back; the customer's widget shows it.
    team_url = f"/api/chats/{chat['chat_id']}/files"
    assert (
        client.post(team_url, files={"file": ("q.pdf", PDF, "application/pdf")}, headers=boss["headers"]).status_code
        == 400
    )
    client.post(f"/api/chats/{chat['chat_id']}/join", headers=boss["headers"])
    r = client.post(team_url, files={"file": ("quote.pdf", PDF, "application/pdf")}, data={"caption": "Your quote"},
                    headers=boss["headers"])  # fmt: skip
    assert r.status_code == 201, r.text
    seen = client.get(f"/api/public/{slug}/chats/{chat['chat_id']}", headers=key).json()
    pdf = [m for m in seen["messages"] if m.get("file")][-1]
    assert pdf["text"] == "Your quote" and pdf["file"]["mime"] == "application/pdf"
    download = client.get("/api/files/" + pdf["file"]["url"].rsplit("/", 1)[1])
    assert download.headers["content-disposition"].startswith("attachment")


# ---------------- WhatsApp / Messenger / Instagram ----------------
@pytest.fixture
def meta(monkeypatch):
    monkeypatch.setattr(config, "META_APP_SECRET", "app-secret-for-tests")
    monkeypatch.setattr(config, "META_VERIFY_TOKEN", "verify-me")
    sent: list[tuple[str, str, dict]] = []

    def graph(method, path, token, **kw):
        if method == "GET":
            return {"display_phone_number": "+1 555 0100", "verified_name": "Chat Cafe", "name": "Chat Cafe"}
        sent.append((path, token, kw.get("json")))
        return {"messages": [{"id": "wamid.out"}]}

    monkeypatch.setattr(channels, "_graph", graph)
    monkeypatch.setattr(channels._pool, "submit", lambda fn, *a: fn(*a))  # background work runs at once
    return sent


def _deliver(client, payload, secret="app-secret-for-tests"):
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/api/channels/meta", content=body, headers={"X-Hub-Signature-256": sig,
                                                                    "Content-Type": "application/json"})  # fmt: skip


def _wa(text, mid, phone_id="1098765432"):
    return {
        "object": "whatsapp_business_account",
        "entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": phone_id},
            "contacts": [{"wa_id": "15615550142", "profile": {"name": "Ana Ruiz"}}],
            "messages": [{"from": "15615550142", "id": mid, "type": "text", "text": {"body": text}}],
        }}]}],
    }  # fmt: skip


def test_whatsapp_in_the_inbox(client, meta):
    boss, _slug = _biz(client, "Chat Cafe")
    h = boss["headers"]
    # Meta's one-time check of the webhook address.
    ok = client.get("/api/channels/meta?hub.mode=subscribe&hub.verify_token=verify-me&hub.challenge=42")
    assert ok.status_code == 200 and ok.text == "42"
    assert client.get("/api/channels/meta?hub.mode=subscribe&hub.verify_token=nope&hub.challenge=1").status_code == 403

    r = client.post("/api/channels", json={"kind": "whatsapp", "external_id": "1098765432", "token": "EAAG" + "x" * 40},
                    headers=h)  # fmt: skip
    assert r.status_code == 201, r.text
    assert r.json()["label"] == "+1 555 0100 · Chat Cafe"
    listed = client.get("/api/channels", headers=h).json()
    assert listed["ready"] is True and "token" not in json.dumps(listed["connected"])

    # A forged delivery is refused; a real one is answered on WhatsApp.
    assert _deliver(client, _wa("How much is HBO?", "wamid.1"), secret="wrong").status_code == 403
    assert _deliver(client, _wa("How much is HBO?", "wamid.1")).json() == {"received": 1}
    assert _deliver(client, _wa("How much is HBO?", "wamid.1")).status_code == 200  # Meta retried: not twice
    answers = [j for p, _t, j in meta if p == "1098765432/messages"]
    assert len(answers) == 1 and answers[0]["to"] == "15615550142" and "15.99" in answers[0]["text"]["body"]
    assert meta[0][1] == "EAAG" + "x" * 40  # the stored token is decrypted for sending

    # It's a chat in the Inbox with the customer's name and number; the team can join and reply there.
    rows = client.get("/api/chats", headers=h).json()
    chat = [c for c in rows if c.get("channel") == "whatsapp"][0]
    assert chat["visitor_name"] == "Ana Ruiz"
    _deliver(client, _wa("I want to talk to a person", "wamid.2"))
    client.post(f"/api/chats/{chat['id']}/join", headers=h)
    client.post(f"/api/chats/{chat['id']}/reply", json={"text": "Hi Ana, Sam here."}, headers=h)
    texts = [j["text"]["body"] for p, _t, j in meta if j and j.get("type") == "text"]
    assert "Hi Ana, Sam here." in texts and any("joined the chat" in t for t in texts)

    # Another business can't take over the same number.
    other = signup(client, "Copy Cafe", f"copy-{uuid.uuid4().hex[:6]}@example.com")
    r = client.post("/api/channels", json={"kind": "whatsapp", "external_id": "1098765432", "token": "EAAG" + "y" * 40},
                    headers=other["headers"])  # fmt: skip
    assert r.status_code == 400


def test_messenger_parse_skips_echoes():
    payload = {
        "object": "page",
        "entry": [{"id": "555", "messaging": [
            {"sender": {"id": "u1"}, "message": {"mid": "m1", "text": "Hi"}},
            {"sender": {"id": "555"}, "message": {"mid": "m2", "text": "Our reply", "is_echo": True}},
            {"sender": {"id": "u1"}, "message": {"mid": "m3", "attachments": [
                {"type": "image", "payload": {"url": "https://cdn.example.com/a.jpg"}}]}},
        ]}],
    }  # fmt: skip
    items = channels.parse(payload)
    assert [(i["kind"], i["mid"]) for i in items] == [("messenger", "m1"), ("messenger", "m3")]
    assert items[1]["media"]["url"].startswith("https://")


def test_tokens_are_encrypted():
    sealed = channels.seal("EAAG-secret-token")
    assert "EAAG" not in sealed and channels.unseal(sealed) == "EAAG-secret-token"
    assert channels.unseal("garbage") == ""


# ---------------- Custom actions ----------------
@pytest.fixture
def shop(monkeypatch):
    calls: list[httpx.Request] = []
    reply = {"status": 200, "json": {"order": {"status": "shipped", "eta": "Friday"}}}

    def handler(request):
        calls.append(request)
        return httpx.Response(reply["status"], json=reply["json"])

    real = httpx.Client
    monkeypatch.setattr(actions.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(webhooks, "check_url", lambda url: url)  # no real DNS in tests
    return calls, reply


def test_order_lookup(client, shop):
    calls, reply = shop
    boss, slug = _biz(client, "Lookup Shop")
    h = boss["headers"]
    bad = client.post("/api/actions", json={"name": "Order status", "keywords": "order", "url": "https://x.com/o"},
                      headers=h)  # fmt: skip
    assert bad.status_code == 400  # no {input}
    r = client.post(
        "/api/actions",
        json={"name": "Order status", "keywords": "order, tracking", "input_label": "order number",
              "url": "https://shop.example.com/orders/{input}"},
        headers=h,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    act = r.json()

    first = _ask(client, slug, "Where is my order?")
    assert first["answer"] == "Sure, I can check that for you. What's your order number?"
    done = _ask(client, slug, "It's A-1234", first)
    assert "Here's what I found for order number A-1234" in done["answer"] and "shipped" in done["answer"]

    sent = calls[-1]
    assert sent.url.path == "/orders/A-1234"
    ts = sent.headers["x-askowl-timestamp"]
    good = hmac.new(act["secret"].encode(), f"{ts}.A-1234".encode(), hashlib.sha256).hexdigest()
    assert sent.headers["x-askowl-signature"] == f"sha256={good}"

    # Number in the first message: answered straight away. The business's system failing: the team takes over.
    reply["status"] = 500
    failed = _ask(client, slug, "tracking for order B-9988 please")
    assert "pass it to our team" in failed["answer"]
    state = client.get(f"/api/chats/{failed['chat_id']}", headers=h).json()
    assert state["status"] == "waiting"
    listed = client.get("/api/actions", headers=h).json()[0]
    assert listed["uses"] == 2 and listed["last_status"] == "Error 500"


def test_order_lookup_with_ai_and_test_button(client, shop, claude):
    _calls, _reply = shop
    boss, slug = _biz(client, "Lookup AI Shop")
    h = boss["headers"]
    act = client.post("/api/actions", json={"name": "Order status", "keywords": "order",
                                            "url": "https://shop.example.com/o/{input}"}, headers=h).json()  # fmt: skip
    out = _ask(client, slug, "Has order A-1234 shipped?")
    assert out["answer"] == "Your order A-1234 has shipped and arrives Friday."
    t = client.post(f"/api/actions/{act['id']}/test", json={"value": "A-1234"}, headers=h).json()
    assert t["status"] == 200 and "shipped" in t["body"] and t["answer"].startswith("Your order")


def test_extract_kinds():
    a = actions.CustomAction(input_kind="code", keywords="order")
    assert actions.extract(a, "order A-1234 please") == "A-1234"
    assert actions.extract(a, "my order please") is None
    a.input_kind = "email"
    assert actions.extract(a, "it's ana@example.com") == "ana@example.com"
    a.input_kind = "phone"
    assert actions.extract(a, "call (561) 555-0142") == "5615550142"


def test_every_way_of_asking_for_a_person():
    """Found on the live site: "Please connect me to a person" got an AI reply saying it couldn't transfer."""
    from app.services.rag import wants_human

    asks = [
        "Please connect me to a person",
        "put me through to your team",
        "can I chat with someone from the team?",
        "transfer me to customer service",
        "I'd like to talk to the owner",
        "Is there a person available?",
        "quiero hablar con el equipo",
    ]
    for text in asks:
        assert wants_human(text), text
    for text in ["How much is a cake?", "Do you have staff parking?", "Can I get a cake for someone's birthday?"]:
        assert not wants_human(text), text
