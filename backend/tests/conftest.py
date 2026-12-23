"""Shared test setup: every test session uses a throwaway database, never the real one."""

import smtplib

import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.db import session


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    import os

    config.DB_PATH = tmp_path_factory.mktemp("db") / "test.db"
    # Set TEST_DATABASE_URL to run the suite against Postgres (as in production).
    config.DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
    config.SEED_DEMO = True
    # Keyword search keeps the suite fast and model-free; tests/test_semantic.py turns models on.
    config.SEMANTIC_SEARCH = "off"
    config.SIGNUPS_PER_IP_DAY = 0
    config.SIGNUP_ONE_PER_DOMAIN = False  # tests reuse company domains
    config.SIGNUP_VERIFY_EMAIL = False  # test_signup_rules turns these on
    config.ANSWER_CACHE_SECONDS = 0  # test_layers turns the answer cache on
    config.FULL_KB_CHARS = 0  # the search route is what most tests check; test_full_knowledge turns this on
    from app.services import answer_cache

    answer_cache.clear()
    session.reset_engine()
    from app.main import app

    with TestClient(app) as c:  # runs startup: creates tables + demo business
        yield c
    session.reset_engine()


def signup(client, business: str, email: str, plan: str = "early_access") -> dict:
    """A new business. New sign-ups start on the free trial; most tests use "early_access" (everything on)
    so they test the feature, not the plan. Pass plan="trial" to keep the trial."""
    r = client.post(
        "/api/auth/signup",
        json={"business_name": business, "email": email, "password": "correct-horse-1"},
    )
    assert r.status_code == 201, r.text
    data = r.json()
    data["headers"] = {"Authorization": f"Bearer {data['token']}"}
    if plan != "trial":
        set_plan(data["org"]["slug"], plan)
    return data


def set_plan(slug: str, plan: str, **fields) -> None:
    from app.db.models import Organization
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        org = db.query(Organization).filter(Organization.slug == slug).one()
        org.plan = plan
        for k, v in fields.items():
            setattr(org, k, v)
        db.commit()


@pytest.fixture(scope="session")
def demo(client) -> dict:
    r = client.post("/api/auth/login", json={"email": "demo@askowl.ai", "password": "demo1234"})
    assert r.status_code == 200, r.text
    data = r.json()
    data["headers"] = {"Authorization": f"Bearer {data['token']}"}
    return data


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Each test starts with no login/reset/widget attempts counted, and keyword search."""
    config.SEMANTIC_SEARCH = "off"
    from app.api.routes import auth, public

    config.SIGNUPS_PER_IP_DAY = 0
    config.SIGNUP_ONE_PER_DOMAIN = False  # tests reuse company domains
    config.SIGNUP_VERIFY_EMAIL = False  # test_signup_rules turns these on
    auth._signups.clear()

    for limiter in (
        auth.login_fails_email,
        auth.login_fails_ip,
        auth.forgot_email,
        auth.forgot_ip,
        auth.reset_tries_ip,
        public.widget_limit,
    ):
        limiter.clear()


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
    """A pretend SMTP server: emails land in mail.sent instead of being sent."""
    from app.core import config

    FakeSMTP.sent, FakeSMTP.fail_login = [], False
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(config, "SMTP_USER", "me@example.com")
    monkeypatch.setattr(config, "SMTP_PASSWORD", "secret-app-password")
    monkeypatch.setattr(config, "SMTP_FROM", "me@example.com")
    return FakeSMTP
