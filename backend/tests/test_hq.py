"""AskOwl HQ: the server owner's view of every business."""

import pytest

from app.core import config
from tests.conftest import set_plan, signup


@pytest.fixture
def boss(client, monkeypatch):
    r = client.post("/api/auth/login", json={"email": "founder@hqowner.com", "password": "correct-horse-1"})
    if r.status_code == 200:
        me = r.json() | {"headers": {"Authorization": f"Bearer {r.json()['token']}"}}
    else:
        me = signup(client, "HQ Owner Co", "founder@hqowner.com")
    monkeypatch.setattr(config, "PLATFORM_ADMINS", frozenset({"founder@hqowner.com"}))
    return me


def test_only_platform_admins_get_in(client, boss):
    other = signup(client, "Nosy Dental", "boss@nosydental.com")
    for path in ("/api/hq/summary", "/api/hq/businesses"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=other["headers"]).status_code == 404  # HQ isn't even admitted to
        assert client.get(path, headers=boss["headers"]).status_code == 200
    assert client.get("/api/auth/me", headers=boss["headers"]).json()["user"]["platform_admin"] is True
    assert client.get("/api/auth/me", headers=other["headers"]).json()["user"]["platform_admin"] is False
    r = client.post("/api/hq/businesses/1/free", json={"free": True}, headers=other["headers"])
    assert r.status_code == 404


def test_counts_plans_and_revenue(client, boss):
    h = boss["headers"]
    before = client.get("/api/hq/summary", headers=h).json()
    trial = signup(client, "Trial Paws", "boss@trialpaws.com", plan="trial")
    paid = signup(client, "Paid Paws", "boss@paidpaws.com")
    set_plan(paid["org"]["slug"], "growth", subscription_status="active", billing_interval="month")
    yearly = signup(client, "Yearly Paws", "boss@yearlypaws.com")
    set_plan(yearly["org"]["slug"], "pro", subscription_status="active", billing_interval="year")
    client.post("/api/ask", json={"question": "hello?"}, headers=paid["headers"])
    s = client.get("/api/hq/summary", headers=h).json()
    assert s["businesses"] == before["businesses"] + 3 and s["new_7d"] >= 3
    assert s["mrr"] == pytest.approx(before["mrr"] + 49 + 82.5)  # Pro yearly $990 / 12
    assert s["paying"] == before["paying"] + 2 and s["trials"] == before["trials"] + 1
    assert len(s["signups"]) == 30 and s["signups"][-1]["count"] >= 3
    rows = {r["slug"]: r for r in client.get("/api/hq/businesses", headers=h).json()["businesses"]}
    assert rows[paid["org"]["slug"]]["status_name"] == "Paying" and rows[paid["org"]["slug"]]["monthly_value"] == 49
    assert rows[paid["org"]["slug"]]["owner"] == "boss@paidpaws.com"
    assert rows[paid["org"]["slug"]]["conversations_30d"] == 1
    assert rows[trial["org"]["slug"]]["status"] == "trial" and rows[trial["org"]["slug"]]["monthly_value"] == 0
    # Search and filter
    found = client.get("/api/hq/businesses?q=paidpaws", headers=h).json()["businesses"]
    assert [r["name"] for r in found] == ["Paid Paws"]
    found = client.get("/api/hq/businesses?status=trial", headers=h).json()["businesses"]
    assert all(r["status"] == "trial" for r in found) and any(r["name"] == "Trial Paws" for r in found)


def test_extend_trial_and_free_access(client, boss, monkeypatch):
    from datetime import UTC, datetime, timedelta

    h = boss["headers"]
    t = signup(client, "Late Paws", "boss@latepaws.com", plan="trial")
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    set_plan(t["org"]["slug"], "trial", trial_ends_at=datetime.now(UTC) - timedelta(days=2))
    org_id = client.get("/api/auth/me", headers=t["headers"]).json()["org"]["id"]
    r = client.post(f"/api/hq/businesses/{org_id}/extend-trial", json={"days": 7}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "trial" and r.json()["days_left"] == 7  # from today
    assert r.json()["answering"] is True
    r = client.post(f"/api/hq/businesses/{org_id}/free", json={"free": True}, headers=h)
    assert r.json()["status"] == "early_access"
    r = client.post(f"/api/hq/businesses/{org_id}/free", json={"free": False}, headers=h)
    assert r.json()["status"] == "trial" and r.json()["days_left"] == config.TRIAL_DAYS
    # Businesses paying through Stripe are changed in Stripe, not here
    set_plan(t["org"]["slug"], "growth", subscription_status="active", stripe_subscription_id="sub_1")
    r = client.post(f"/api/hq/businesses/{org_id}/free", json={"free": True}, headers=h)
    assert r.status_code == 400 and "Stripe" in r.json()["detail"]
    assert client.post(f"/api/hq/businesses/{org_id}/extend-trial", json={"days": 99}, headers=h).status_code == 422
    assert client.post("/api/hq/businesses/999999/free", json={"free": True}, headers=h).status_code == 400


def test_funnel_attention_trend_and_health(client, boss, monkeypatch):
    from datetime import UTC, datetime, timedelta

    h = boss["headers"]
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    ending = signup(client, "Ending Soon Cafe", "boss@endingsoon.com", plan="trial")
    set_plan(ending["org"]["slug"], "trial", trial_ends_at=datetime.now(UTC) + timedelta(days=2))
    failed = signup(client, "Declined Cafe", "boss@declined.com")
    set_plan(failed["org"]["slug"], "growth", subscription_status="past_due", current_period_end=datetime.now(UTC))
    live = signup(client, "Live Cafe", "boss@livecafe.com")
    doc = {"files": ("faq.md", b"# Hours\nWe open at 8 AM.", "text/markdown")}
    client.post("/api/documents", files=doc, headers=live["headers"])
    client.post(f"/api/public/{live['org']['slug']}/ask", json={"question": "When do you open?"})
    s = client.get("/api/hq/summary", headers=h).json()
    steps = {f["step"]: f for f in s["funnel"]}
    assert list(steps) == ["Signed up", "Added knowledge", "Went live", "Paying"]
    assert steps["Signed up"]["count"] == s["businesses"] and steps["Signed up"]["share"] == 1
    assert steps["Went live"]["count"] >= 1 and steps["Added knowledge"]["count"] >= steps["Went live"]["count"] - 1
    reasons = {a["name"]: a["reason"] for a in s["attention"]}
    assert reasons["Declined Cafe"] == "Payment failed" and reasons["Ending Soon Cafe"] == "Trial ends in 2 days"
    assert [a["name"] for a in s["attention"]].index("Declined Cafe") < [a["name"] for a in s["attention"]].index(
        "Ending Soon Cafe"
    )  # most urgent first
    assert s["trend"][-1]["day"] == datetime.now(UTC).date().isoformat()
    assert s["trend"][-1]["businesses"] == s["businesses"]
    assert s["health"]["version"] and s["health"]["billing"] == "test" and s["health"]["conversations_24h"] >= 1
    assert s["recent"][0]["name"] == "Live Cafe" and s["arr"] == round(s["mrr"] * 12, 2)
