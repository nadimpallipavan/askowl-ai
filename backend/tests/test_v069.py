"""Match my website, learning answers from the team, and asking instead of handing off unclear messages."""

import io
import uuid

from app.services import llm, rag, site_style
from tests.conftest import signup

DOC = (b"# Clear Dental\n\n## Prices\nA cleaning is $120. Whitening is $350.\n\n## Opening hours\nMonday to Friday "
       b"8am to 6pm.\n\n## Insurance\nWe accept Delta Dental and Cigna.\n")  # fmt: skip


def _biz(client):
    b = signup(client, "Clear Dental", f"boss-{uuid.uuid4().hex[:8]}@cleardental.com", plan="trial")
    client.post("/api/documents", headers=b["headers"], files={"files": ("d.md", io.BytesIO(DOC), "text/markdown")})
    return b


def _ask(client, slug, q, **extra):
    return client.post(f"/api/public/{slug}/ask", json={"question": q, **extra}).json()


# ---------------- Match my website
def test_brand_colour_is_read_from_the_design():
    assert site_style.pick_color("#ff7a00", [], [])[1] == "theme"
    color, src = site_style.pick_color("", [":root{--color-primary:#2fbf71} body{color:#333}"], [])
    assert src == "brand"
    css = "body{color:#333;background:#fafafa} .btn{background:#c2185b} a{color:#c2185b} p{color:#555}"
    assert site_style.pick_color("", [css], []) == ("#c2185b", "page")
    assert site_style.pick_color("", ["body{color:#333;background:#fff}"], []) is None  # greys only: nothing


def test_suggested_colours_keep_white_text_readable():
    for light in ((255, 230, 0), (47, 191, 113), (135, 206, 250)):
        dark = site_style.readable(light)
        assert 1.05 / (site_style._luminance(dark) + 0.05) >= 4.5


def test_match_website_checks_addresses(client):
    h = _biz(client)["headers"]
    r = client.post("/api/settings/match-website", json={"url": "http://127.0.0.1:9/"}, headers=h)
    assert r.status_code == 400  # private addresses are never fetched
    r = client.post("/api/settings/match-website/apply", json={"logo_url": "http://10.0.0.5/logo.png"}, headers=h)
    assert r.status_code == 400


# ---------------- Learning from the team
def test_team_answers_become_one_click_lessons(client):
    b = _biz(client)
    h, slug = b["headers"], b["org"]["slug"]
    a = _ask(client, slug, "Do you see kids under five?")
    assert a["handoff"]
    cid = a["chat_id"]
    assert client.post(f"/api/chats/{cid}/join", headers=h).status_code in (200, 201)
    client.post(f"/api/chats/{cid}/reply", json={"text": "One moment"}, headers=h)  # not a real answer
    assert client.get("/api/learn", headers=h).json()["suggestions"] == []
    client.post(f"/api/chats/{cid}/reply", json={"text": "Yes, we see children from age 2 with a parent."}, headers=h)
    s = client.get("/api/learn", headers=h).json()["suggestions"]
    assert len(s) == 1 and s[0]["question"] == "Do you see kids under five?" and "age 2" in s[0]["answer"]

    r = client.post(f"/api/learn/{s[0]['id']}/approve", json={"answer": "Yes, we see children from age 2."}, headers=h)
    assert r.status_code == 200
    assert client.get("/api/learn", headers=h).json()["suggestions"] == []
    again = _ask(client, slug, "Do you see kids under five?")
    assert not again["handoff"] and "age 2" in again["answer"]  # learned for every customer


def test_asks_for_a_person_are_not_lessons(client):
    b = _biz(client)
    h, slug = b["headers"], b["org"]["slug"]
    a = _ask(client, slug, "Can I talk to a real person please?")
    client.post(f"/api/chats/{a['chat_id']}/join", headers=h)
    client.post(f"/api/chats/{a['chat_id']}/reply", json={"text": "Hi, I'm Sam from the front desk, how can I help?"},
                headers=h)  # fmt: skip
    assert client.get("/api/learn", headers=h).json()["suggestions"] == []


# ---------------- Asking instead of handing off
def test_unclear_messages_get_a_question_back(client):
    slug = _biz(client)["org"]["slug"]
    for q in ("help", "i have a question", "need info", "options"):
        a = _ask(client, slug, q)
        assert not a["handoff"] and "Prices" in a["answer"] and "?" in a["answer"], q
    assert _ask(client, slug, "is there a student discount?")["handoff"]  # a business question we can't answer: team


def test_asking_twice_hands_over_to_a_person(client):
    slug = _biz(client)["org"]["slug"]
    first = _ask(client, slug, "help")
    assert not first["handoff"]
    key = first["chat_key"]
    second = client.post(f"/api/public/{slug}/ask", json={"question": "something", "chat_id": first["chat_id"]},
                         headers={"X-Chat-Key": key}).json()  # fmt: skip
    assert second["handoff"]


def test_ai_clarifies_in_its_own_words(monkeypatch):
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "generate", lambda *a, **k: "CLARIFY: Happy to help! Is it about a cleaning or a filling?")
    out = rag._converse(type("O", (), {"name": "Clear Dental", "ai_tone": "", "tone": "", "custom_instructions": ""})(),
                        "[Prices]\nA cleaning is $120.", "teeth", "chat", [])  # fmt: skip
    assert out == "CLARIFY:Happy to help! Is it about a cleaning or a filling?"


# ---------------- Unrelated questions: say so kindly, don't pass them on
def test_ai_says_kindly_when_something_isnt_offered(monkeypatch):
    seen = []

    def fake(system, user, max_tokens=400, smart=False):
        seen.append(user)
        return "OFFTOPIC: We're a dental clinic, so we don't sell car parts. Happy to help with cleanings or insurance."

    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "generate", fake)
    org = type("O", (), {"name": "Clear Dental", "ai_tone": "", "tone": "", "custom_instructions": ""})()
    out = rag._converse(org, "[Prices]\nA cleaning is $120.", "do you sell car parts?", "chat", [],
                        about="Clear Dental. Topics it covers: Prices, Insurance.")  # fmt: skip
    assert out.startswith("OFFTOPIC:We're a dental clinic") and "WHAT Clear Dental DOES" in seen[0]


def test_live_fixes_unrelated_replies_and_travel_bookings():
    from app.services import booking, guard

    reply = "We're a bakery, so we don't sell car parts. I'm happy to help with cakes, delivery or booking a visit."
    assert not guard.leaks_prompt(reply)  # reusing the instructions' example wording is fine
    assert not booking.wants_booking("can I book a flight to Miami?")
    assert booking.wants_booking("I want to book a cleaning") and booking.wants_booking("book a table for 4")


def test_personal_and_language_questions(client):
    slug = _biz(client)["org"]["slug"]
    a = _ask(client, slug, "can you speak hindi")
    assert not a["handoff"] and "English" in a["answer"]
    assert _ask(client, slug, "can you speak to my manager")["handoff"]  # that's asking for a person
    a = _ask(client, slug, "is anyone there?")
    assert "hear" not in a["answer"]


def test_answers_start_with_the_answer():
    assert rag.polish("Great, thanks for your interest in AskOwl! You can try it free.") == "You can try it free."
    assert rag.polish("Great question! Our hours are 9 to 5.") == "Our hours are 9 to 5."
    assert rag.polish("Absolutely! We open at 8.") == "We open at 8."
    assert rag.polish("Yes, we accept Cigna.") == "Yes, we accept Cigna."  # real answers are untouched
    assert rag.polish("Great.") == "Great."  # never left empty


def test_written_answers_are_polished(monkeypatch):
    monkeypatch.setattr(llm, "generate", lambda *a, **k: "Great question! A cleaning is $120.")
    monkeypatch.setattr(rag, "_prompt", lambda *a, **k: ("s", "u", 300))
    assert rag._write(None, "A cleaning is $120.", "how much is a cleaning", "chat", []) == "A cleaning is $120."


# ---------------- Everyday messages that aren't questions
def test_everyday_messages_get_natural_replies(client):
    slug = _biz(client)["org"]["slug"]
    cases = {"u r service is good": "kind of you", "nvm": "No problem", "no": "No problem", "lol": "😊",
             "what?": "wasn't clear", "that's wrong": "Sorry about that", "great job": "kind of you"}  # fmt: skip
    for msg, want in cases.items():
        a = _ask(client, slug, msg)
        assert want in a["answer"] and not a["handoff"], msg
    assert _ask(client, slug, "can you call me")["handoff"]  # a callback request goes to the team


def test_while_waiting_for_the_team(client):
    b = _biz(client)
    h, slug = b["headers"], b["org"]["slug"]
    a = _ask(client, slug, "can I talk to a person")
    cid, key = a["chat_id"], {"X-Chat-Key": a["chat_key"]}
    first_form = bool(a.get("contact_key"))
    w = client.post(f"/api/public/{slug}/ask", json={"question": "when will they reply?", "chat_id": cid},
                    headers=key).json()  # fmt: skip
    assert "with our team" in w["answer"] and not w.get("contact_key")
    again = client.post(f"/api/public/{slug}/ask", json={"question": "is there a student discount?", "chat_id": cid},
                        headers=key).json()  # fmt: skip
    assert first_form and not again.get("contact_key")  # the email form shows once per conversation
    e = client.post(f"/api/public/{slug}/ask", json={"question": "my email is sam@example.com", "chat_id": cid},
                    headers=key).json()  # fmt: skip
    assert "sam@example.com" in e["answer"]
    t = client.get(f"/api/tickets/{a['ticket_id']}", headers=h).json()
    assert t["contact"] == "sam@example.com"


def test_yes_after_offering_the_team_passes_it_on(client):
    slug = _biz(client)["org"]["slug"]
    a = _ask(client, slug, "that's wrong")
    yes = client.post(f"/api/public/{slug}/ask", json={"question": "yes", "chat_id": a["chat_id"]},
                      headers={"X-Chat-Key": a["chat_key"]}).json()  # fmt: skip
    assert yes["handoff"]


def test_personal_questions_to_the_assistant(client):
    from app.services import smalltalk

    slug = _biz(client)["org"]["slug"]
    for q in ("what is u r color", "how old r u", "are you married", "are you chatgpt", "do you sleep"):
        a = _ask(client, slug, q)
        assert "AI assistant" in a["answer"] and not a["handoff"], q
    assert smalltalk.kind("are you a robot") == "robot"  # the robot answer still wins
    for q in ("where are you", "what is your phone number", "what is your address", "where are you based"):
        assert smalltalk.kind(q) == "", q  # business questions: answered from the documents


def test_english_isnt_mistaken_for_spanish():
    from app.services import language

    for q in ("tell me a joke", "write me a poem", "teach me python", "give me a discount", "me too"):
        assert language.detect(q) in ("en", None), q
    for q in ("me encanta", "hola, cuánto cuesta?", "quiero usar su servicio", "cuéntame un chiste"):
        assert language.detect(q) == "es", q


def test_code_words_and_setup_talk_never_reach_customers():
    from app.services import guard

    assert guard.check_reply("OFFTOPIC:Sorry, I can't check that.")[0] == "Sorry, I can't check that."
    clean, _ = guard.check_reply("The context doesn't list a phone number. You can email hello@x.com.")
    assert clean == "You can email hello@x.com."
    assert guard.check_reply("We open at 8.") == ("We open at 8.", [])


def test_date_and_time_questions_use_the_business_clock(client):
    slug = _biz(client)["org"]["slug"]
    a = _ask(client, slug, "what day is it today")
    assert a["answer"].startswith("Today is") and not a["handoff"]
    assert "It's" in _ask(client, slug, "whats the time")["answer"]
    assert not rag._DATE_Q.match("what time do you open")  # the business's hours, from its documents
