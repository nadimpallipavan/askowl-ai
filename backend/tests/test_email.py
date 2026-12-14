"""Invite emails over SMTP, checked with a pretend mail server."""

import smtplib

import pytest

from app.core import config
from app.services import email
from tests.conftest import signup


class FakeSMTP:
    sent: list = []
    fail_login = False

    def __init__(self, host, port, timeout=None, **kw):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"bad login")

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


@pytest.fixture
def mail(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail_login = [], False
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(config, "SMTP_USER", "me@example.com")
    monkeypatch.setattr(config, "SMTP_PASSWORD", "secret-app-password")
    monkeypatch.setattr(config, "SMTP_FROM", "me@example.com")
    return FakeSMTP


def _body(msg, kind):
    part = msg.get_body(preferencelist=(kind,))
    return part.get_content()


def test_invite_is_emailed(client, mail):
    boss = signup(client, "Mail <b>Bistro</b>", "boss@mailbistro.com")
    h = boss["headers"]
    assert client.get("/api/team", headers=h).json()["email_enabled"] is True

    r = client.post("/api/team/invites", json={"email": "ann@mailbistro.com", "role": "agent"}, headers=h).json()
    assert r["emailed"] is True and r["email_error"] == "" and "#invite=" in r["link"]
    msg = mail.sent[-1]
    assert msg["To"] == "ann@mailbistro.com" and "me@example.com" in msg["From"]
    assert "Mail <b>Bistro</b>" in msg["Subject"]
    assert r["link"] in _body(msg, "plain")
    html = _body(msg, "html")
    assert "Mail &lt;b&gt;Bistro&lt;/b&gt;" in html and "<b>Bistro</b>" not in html  # names are escaped
    assert "secret-app-password" not in msg.as_string()

    # The emailed link works.
    token = r["link"].split("#invite=")[1]
    assert client.get(f"/api/invites/{token}").json()["email"] == "ann@mailbistro.com"

    # Choosing "don't email" still makes a link.
    r2 = client.post(
        "/api/team/invites", json={"email": "bo@mailbistro.com", "role": "agent", "send_email": False}, headers=h
    ).json()
    assert r2["emailed"] is False and len(mail.sent) == 1

    t = client.post("/api/team/test-email", headers=h)
    assert t.status_code == 200 and mail.sent[-1]["To"] == "boss@mailbistro.com"


def test_email_failure_still_gives_the_link(client, mail):
    boss = signup(client, "Broken Mail Cafe", "boss@brokenmail.com")
    mail.fail_login = True
    r = client.post(
        "/api/team/invites", json={"email": "cy@brokenmail.com", "role": "agent"}, headers=boss["headers"]
    ).json()
    assert r["emailed"] is False and "rejected the login" in r["email_error"] and "#invite=" in r["link"]
    assert "secret" not in r["email_error"]
    t = client.post("/api/team/test-email", headers=boss["headers"])
    assert t.status_code == 502 and "rejected the login" in t.json()["detail"]


def test_without_email_settings(client, monkeypatch):
    monkeypatch.setattr(config, "SMTP_HOST", "")
    boss = signup(client, "No Mail Shop", "boss@nomail.com")
    h = boss["headers"]
    assert client.get("/api/team", headers=h).json()["email_enabled"] is False
    r = client.post("/api/team/invites", json={"email": "di@nomail.com", "role": "agent"}, headers=h).json()
    assert r["emailed"] is False and r["email_error"] == "" and "#invite=" in r["link"]
    assert client.post("/api/team/test-email", headers=h).status_code == 400
    assert email.enabled() is False
