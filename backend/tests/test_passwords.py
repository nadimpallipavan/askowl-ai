"""Forgot password, reset links, logging out old sessions, and login attempt limits."""

from datetime import UTC, datetime, timedelta

from app.core import config
from app.db import session
from app.db.models import PasswordReset
from tests.conftest import signup


def _reset_token(mail):
    text = mail.sent[-1].get_body(preferencelist=("plain",)).get_content()
    assert "/app/#reset=" in text
    return text.split("#reset=")[1].split()[0]


def test_forgot_password_flow(client, mail):
    boss = signup(client, "Reset Diner", "boss@resetdiner.com")
    old = boss["headers"]

    # Same reply for a real and an unknown email; only the real one gets mail.
    r1 = client.post("/api/auth/forgot", json={"email": "nobody@resetdiner.com"})
    r2 = client.post("/api/auth/forgot", json={"email": "Boss@ResetDiner.com"})
    assert r1.status_code == r2.status_code == 200 and r1.json() == r2.json()
    assert len(mail.sent) == 1 and mail.sent[0]["To"] == "boss@resetdiner.com"
    assert "Reset your" in mail.sent[0]["Subject"]

    token = _reset_token(mail)
    with session.SessionLocal() as db:  # only a fingerprint is stored
        assert db.query(PasswordReset).filter(PasswordReset.token_hash == token).count() == 0
    assert client.get(f"/api/auth/reset/{token}").json() == {"email": "boss@resetdiner.com"}
    assert client.post(f"/api/auth/reset/{token}", json={"password": "short"}).status_code == 422

    r = client.post(f"/api/auth/reset/{token}", json={"password": "brand-new-pass-1"})
    assert r.status_code == 200 and r.json()["user"]["email"] == "boss@resetdiner.com"
    new = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/auth/me", headers=new).status_code == 200
    assert client.get("/api/auth/me", headers=old).status_code == 401  # other devices are logged out
    login = client.post("/api/auth/login", json={"email": "boss@resetdiner.com", "password": "brand-new-pass-1"})
    assert login.status_code == 200
    assert (
        client.post("/api/auth/login", json={"email": "boss@resetdiner.com", "password": "correct-horse-1"}).status_code
        == 401
    )

    # Links work once, a newer link replaces an older one, and old links expire.
    assert client.post(f"/api/auth/reset/{token}", json={"password": "another-pass-1"}).status_code == 400
    client.post("/api/auth/forgot", json={"email": "boss@resetdiner.com"})
    first = _reset_token(mail)
    client.post("/api/auth/forgot", json={"email": "boss@resetdiner.com"})
    second = _reset_token(mail)
    assert client.get(f"/api/auth/reset/{first}").status_code == 404
    with session.SessionLocal() as db:
        for row in db.query(PasswordReset).all():
            row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    assert client.get(f"/api/auth/reset/{second}").status_code == 404
    assert client.get("/api/auth/reset/made-up-token").status_code == 404


def test_forgot_limits_and_email_off(client, mail, monkeypatch):
    signup(client, "Spam Target", "boss@spamtarget.com")
    for _ in range(5):
        assert client.post("/api/auth/forgot", json={"email": "boss@spamtarget.com"}).status_code == 200
    assert len(mail.sent) == 3  # at most 3 emails per hour to one address, same reply every time
    for _ in range(5):
        client.post("/api/auth/forgot", json={"email": "x@y.com"})
    r = client.post("/api/auth/forgot", json={"email": "boss@spamtarget.com"})
    assert r.status_code == 429 and "wait" in r.json()["detail"]  # 10 requests per hour from one visitor

    from app.api.routes import auth

    auth.forgot_ip.clear()
    monkeypatch.setattr(config, "SMTP_HOST", "")
    r = client.post("/api/auth/forgot", json={"email": "boss@spamtarget.com"})
    assert r.status_code == 503 and "owner" in r.json()["detail"]


def test_login_attempt_limits(client):
    signup(client, "Guess Proof", "boss@guessproof.com")
    bad = {"email": "boss@guessproof.com", "password": "wrong-guess"}
    for _ in range(10):
        assert client.post("/api/auth/login", json=bad).status_code == 401
    r = client.post("/api/auth/login", json=bad)
    assert r.status_code == 429 and "15 minutes" in r.json()["detail"]
    # Even the right password waits, so guessing can't continue.
    good = {"email": "boss@guessproof.com", "password": "correct-horse-1"}
    assert client.post("/api/auth/login", json=good).status_code == 429
    # Other accounts aren't affected.
    signup(client, "Other Shop", "boss@othershop.com")
    assert (
        client.post("/api/auth/login", json={"email": "boss@othershop.com", "password": "correct-horse-1"}).status_code
        == 200
    )

    # A successful login clears that email's count.
    from app.api.routes import auth

    auth.login_fails_email.clear()
    auth.login_fails_ip.clear()
    for _ in range(5):
        client.post("/api/auth/login", json=bad)
    assert client.post("/api/auth/login", json=good).status_code == 200
    for _ in range(9):
        client.post("/api/auth/login", json=bad)
    assert client.post("/api/auth/login", json=good).status_code == 200  # 9 new fails, still under the limit


def test_one_visitor_trying_many_emails_is_slowed(client):
    for i in range(30):
        client.post("/api/auth/login", json={"email": f"user{i}@nowhere.com", "password": "guess"})
    r = client.post("/api/auth/login", json={"email": "user99@nowhere.com", "password": "guess"})
    assert r.status_code == 429
