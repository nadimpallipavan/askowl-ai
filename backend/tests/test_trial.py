"""The free trial as a business tool: safe AI costs, fewer fake sign-ups, emails that turn trials into
customers, and an AskOwl link that brings new ones."""

from datetime import UTC, datetime, timedelta

from app.core import config
from app.db.models import Organization
from app.db.session import SessionLocal
from app.services import notifications, usage
from tests.conftest import set_plan, signup


def _org(slug):
    db = SessionLocal()
    return db, db.query(Organization).filter(Organization.slug == slug).one()


def test_signup_source_and_daily_limit(client, monkeypatch):
    body = {"business_name": "Ref Bakery", "email": "boss@refbakery.com", "password": "correct-horse-1"}
    r = client.post("/api/auth/signup", json=body | {"source": "chat-Bright Dental!"})
    assert r.status_code == 201
    db, org = _org(r.json()["org"]["slug"])
    assert org.signup_source == "chat-brightdental"
    db.close()
    monkeypatch.setattr(config, "SIGNUPS_PER_IP_DAY", 2)
    from app.api.routes import auth

    auth._signups.clear()
    codes = [
        client.post(
            "/api/auth/signup",
            json={"business_name": f"Farm {i}", "email": f"farm{i}@farm.com", "password": "correct-horse-1"},
        ).status_code  # fmt: skip
        for i in range(3)
    ]
    assert codes == [201, 201, 429]
    auth._signups.clear()


def test_trial_ai_budget_and_branding(client, monkeypatch):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    boss = signup(client, "Budget Bakery", "boss@budgetbakery.com", plan="trial")
    slug = boss["org"]["slug"]
    cfg = client.get(f"/api/public/{slug}/config").json()
    assert cfg["branding"] is True and cfg["brand_url"].endswith(f"/?ref=chat-{slug}")
    assert client.get("/api/billing", headers=boss["headers"]).json()["limits"]["seats"] == 2

    db, org = _org(slug)
    usage.record(org.id, 10_000_000, 0)  # $1.00 of AI at the default price
    assert usage.trial_spend(db, fresh=True) >= 1.0
    monkeypatch.setattr(config, "TRIAL_AI_BUDGET", 0.5)
    assert usage.allowed(db, org) is False  # all trials together are over budget: document answers
    monkeypatch.setattr(config, "TRIAL_AI_BUDGET", 50)
    assert usage.allowed(db, org) is True
    db.close()

    # Paying on Growth: no budget limit. "Powered by AskOwl AI" shows on every plan.
    period = datetime.now(UTC) + timedelta(days=20)
    set_plan(slug, "growth", subscription_status="active", current_period_end=period)
    monkeypatch.setattr(config, "TRIAL_AI_BUDGET", 0)
    db, org = _org(slug)
    assert usage.allowed(db, org) is True
    db.close()
    assert client.get(f"/api/public/{slug}/config").json()["branding"] is True
    set_plan(slug, "starter")
    assert client.get(f"/api/public/{slug}/config").json()["branding"] is True


def test_trial_emails_once_each(client, monkeypatch, mail):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    boss = signup(client, "Nudge Bakery", "boss@nudgebakery.com", plan="trial")
    slug = boss["org"]["slug"]
    now = datetime.now(UTC)

    def run():
        mail.sent.clear()
        with SessionLocal() as db:
            notifications.send_trial_emails(db)
        return [m["Subject"] for m in mail.sent if m["To"] == "boss@nudgebakery.com"]

    assert run() == []  # day 0: nothing
    set_plan(slug, "trial", created_at=now - timedelta(days=4), trial_ends_at=now + timedelta(days=10))
    subjects = run()
    assert len(subjects) == 1 and "on your website" in subjects[0]
    assert run() == []  # only once
    set_plan(slug, "trial", created_at=now - timedelta(days=12), trial_ends_at=now + timedelta(days=2))
    subjects = run()
    assert len(subjects) == 1 and "3 days left" in subjects[0]
    body = mail.sent[0].get_body(("plain",)).get_content()
    assert "questions answered by the assistant" in body
    set_plan(slug, "trial", trial_ends_at=now - timedelta(hours=2))
    subjects = run()
    assert len(subjects) == 1 and "has ended" in subjects[0]
    assert run() == []
