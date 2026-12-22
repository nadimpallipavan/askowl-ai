"""Rules before an account is made, and email confirmation before the chat goes live."""

import re

from app.core import config

GOOD = "correct-horse-1"


def _signup(client, business, email, password=GOOD, **extra):
    body = {"business_name": business, "email": email, "password": password, **extra}
    return client.post("/api/auth/signup", json=body)


def test_temporary_emails_and_weak_passwords_are_refused(client):
    r = _signup(client, "Burner Shop", "x@mailinator.com")
    assert r.status_code == 400 and "Temporary email" in r.json()["detail"]
    r = _signup(client, "Burner Shop", "x@yopmail.com")
    assert r.status_code == 400
    for weak in ("password123", "12345678", "aaaaaaaa", "qwerty123"):
        r = _signup(client, "Weak Shop", "owner@weakshop.com", weak)
        assert r.status_code == 400 and "stronger password" in r.json()["detail"], weak
    assert _signup(client, "Strong Shop", "owner@strongshop.com").status_code == 201


def test_bots_are_stopped_quietly(client):
    r = _signup(client, "Bot Shop", "bot@botshop.com", website="http://spam.example")
    assert r.status_code == 400  # the hidden box people never see was filled in
    r = _signup(client, "Fast Shop", "fast@fastshop.com", elapsed_ms=400)
    assert r.status_code == 400 and "quick" in r.json()["detail"]
    assert _signup(client, "Human Shop", "me@humanshop.com", elapsed_ms=9000).status_code == 201


def test_one_business_per_company_domain(client, monkeypatch, mail):
    monkeypatch.setattr(config, "SIGNUP_ONE_PER_DOMAIN", True)
    assert _signup(client, "Acme Dental", "boss@acmedental.com").status_code == 201
    r = _signup(client, "Acme Dental 2", "assistant@acmedental.com")
    assert r.status_code == 409 and "already has an AskOwl account" in r.json()["detail"]
    assert "Acme Dental" not in r.json()["detail"]  # doesn't reveal the business name or owner
    # Gmail, Outlook and the like: many unrelated people, so the rule doesn't apply
    assert _signup(client, "Jo's Nails", "jo.nails.e2e@gmail.com").status_code == 201
    assert _signup(client, "Sam's Cuts", "sam.cuts.e2e@gmail.com").status_code == 201
    # The colleague asks to join: the owner gets an email (same answer for unknown domains)
    mail.sent.clear()
    r = client.post("/api/auth/join-request", json={"email": "assistant@acmedental.com", "name": "Ana"})
    assert r.status_code == 200 and len(mail.sent) == 1 and mail.sent[0]["To"] == "boss@acmedental.com"
    assert client.post("/api/auth/join-request", json={"email": "x@nobody-here.com"}).json() == {"sent": True}


def test_email_must_be_confirmed_before_the_chat_goes_live(client, monkeypatch, mail):
    monkeypatch.setattr(config, "SIGNUP_VERIFY_EMAIL", True)
    mail.sent.clear()
    r = _signup(client, "Verify Bakery", "owner@verifybakery.com")
    assert r.status_code == 201 and r.json()["org"]["email_verified"] is False
    slug, h = r.json()["org"]["slug"], {"Authorization": f"Bearer {r.json()['token']}"}
    assert len(mail.sent) == 1 and "Confirm your email" in mail.sent[0]["Subject"]
    # Not confirmed yet: the website chat is paused (setup and Try it still work)
    assert client.get(f"/api/public/{slug}/config").json()["paused"] is True
    assert client.post("/api/ask", headers=h, json={"question": "hi"}).status_code == 200
    # Resend, then click the link
    assert client.post("/api/auth/verify/resend", headers=h).json()["sent"] is True
    last = mail.sent[-1]
    body = str(last.get_body(("plain",)).get_content()) if hasattr(last, "get_body") else str(last)
    token = re.search(r"#verify=([\w-]+)", body).group(1)
    assert client.post("/api/auth/verify", json={"token": "x" * 20}).status_code == 400
    assert client.post("/api/auth/verify", json={"token": token}).json()["verified"] is True
    assert client.get(f"/api/public/{slug}/config").json()["paused"] is False
    assert client.get("/api/auth/me", headers=h).json()["org"]["email_verified"] is True
    assert client.post("/api/auth/verify", json={"token": token}).status_code == 400  # a link works once
