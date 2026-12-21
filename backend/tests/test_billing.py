"""Plans, the free trial, feature limits, and Stripe billing (with a stand-in for Stripe's API)."""

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta

import pytest

from app.core import config
from app.services import billing, plans
from tests.conftest import set_plan, signup


class FakeStripe:
    """Answers the Stripe calls AskOwl makes and remembers them."""

    def __init__(self):
        self.calls, self.prices, self.subs, self.n = [], {}, {}, 0

    def _id(self, prefix):
        self.n += 1
        return f"{prefix}_{self.n}"

    def __call__(self, method, path, data=None, params=None):
        self.calls.append((method, path, data or params))
        if path == "prices" and method == "GET":
            key = params["lookup_keys"][0]
            return {"data": [self.prices[key]] if key in self.prices else []}
        if path == "products/search":
            return {"data": []}
        if path == "products":
            return {"id": self._id("prod")}
        if path == "prices":
            price = {"id": self._id("price"), "lookup_key": data["lookup_key"], "metadata": data["metadata"],
                     "recurring": data["recurring"], "unit_amount": data["unit_amount"]}  # fmt: skip
            self.prices[data["lookup_key"]] = price
            return price
        if path == "customers":
            return {"id": self._id("cus")}
        if path == "checkout/sessions":
            return {"id": self._id("cs"), "url": "https://checkout.stripe.test/pay"}
        if path.startswith("subscriptions/") and method == "GET":
            return self.subs[path.split("/")[1]]
        if path.startswith("subscriptions/") and method == "POST":
            sub = self.subs[path.split("/")[1]]
            new = next(p for p in self.prices.values() if p["id"] == data["items"][0]["price"])
            sub["items"]["data"][0]["price"] = new
            return sub
        if path == "billing_portal/sessions":
            return {"url": "https://billing.stripe.test/portal"}
        raise AssertionError(f"unexpected Stripe call {method} {path}")

    def subscription(self, org_id, plan, interval="month", status="active", days=30, customer="cus_x"):
        key = f"askowl_{plan}_{interval}"
        price = self.prices.get(key) or {"id": self._id("price"), "lookup_key": key, "metadata": {"askowl_plan": plan},
                                         "recurring": {"interval": interval}}  # fmt: skip
        self.prices[key] = price
        sub = {
            "id": self._id("sub"),
            "status": status,
            "customer": customer,
            "metadata": {"org_id": str(org_id)},
            "current_period_end": int((datetime.now(UTC) + timedelta(days=days)).timestamp()),
            "items": {"data": [{"id": self._id("si"), "price": price}]},
        }
        self.subs[sub["id"]] = sub
        return sub


@pytest.fixture
def stripe(monkeypatch):
    fake = FakeStripe()
    monkeypatch.setattr(billing, "stripe", fake)
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", "whsec_test")
    billing._price_ids.clear()  # noqa: SLF001
    return fake


def _send(client, event, secret="whsec_test"):
    payload = json.dumps(event).encode()
    t = int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return client.post("/api/billing/webhook", content=payload, headers={"Stripe-Signature": f"t={t},v1={sig}"})


def _org_id(client, h):
    return client.get("/api/auth/me", headers=h).json()["org"]["id"]


def test_stripe_form_encoding():
    """Stripe's nested form fields, as sent over the wire."""
    from urllib.parse import parse_qsl, urlencode

    data = {
        "line_items": [{"price": "price_1", "quantity": 1}],
        "subscription_data": {"metadata": {"org_id": 7}},
        "x": True,
    }
    sent = dict(parse_qsl(urlencode(billing._form(data))))  # noqa: SLF001
    assert sent == {
        "line_items[0][price]": "price_1",
        "line_items[0][quantity]": "1",
        "subscription_data[metadata][org_id]": "7",
        "x": "true",
    }


# ---------------- trial and limits ----------------
def test_new_business_starts_a_trial(client):
    boss = signup(client, "Trial Dental", "boss@trialdental.com", plan="trial")
    b = client.get("/api/billing", headers=boss["headers"]).json()
    assert b["plan"] == "trial" and b["status"] == "trial" and b["days_left"] == config.TRIAL_DAYS
    assert b["limits"]["minutes"] == 30 and "connections" in b["limits"]["features"]
    assert b["answering"] and [p["id"] for p in b["plans"]] == ["starter", "growth", "pro"]
    pub = client.get("/api/plans").json()
    assert pub["trial_days"] == config.TRIAL_DAYS and pub["plans"][1]["popular"]
    assert pub["plans"][0]["monthly"] == 19 and pub["plans"][0]["yearly"] == 190


def test_features_follow_the_plan(client):
    boss = signup(client, "Gate Dental", "boss@gatedental.com", plan="trial")
    h, slug = boss["headers"], boss["org"]["slug"]
    assert client.get("/api/webhooks", headers=h).status_code == 200  # trial = Growth features
    r = client.get("/api/invoice/audits", headers=h)
    assert r.status_code == 402 and "Pro plan" in r.json()["detail"]
    assert client.get("/api/research", headers=h).status_code == 402
    set_plan(slug, "starter", subscription_status="active")
    r = client.get("/api/webhooks", headers=h)
    assert r.status_code == 402 and "Growth plan" in r.json()["detail"]
    set_plan(slug, "pro", subscription_status="active")
    assert client.get("/api/invoice/audits", headers=h).status_code == 200
    assert client.get("/api/research", headers=h).status_code == 200


def test_starter_has_three_team_members(client):
    boss = signup(client, "Seats Dental", "boss@seatsdental.com", plan="starter")
    set_plan(boss["org"]["slug"], "starter", subscription_status="active")
    h = boss["headers"]
    for i in range(2):
        assert (
            client.post(
                "/api/team/invites", json={"email": f"m{i}@seatsdental.com", "role": "agent"}, headers=h
            ).status_code
            == 201
        )
    r = client.post("/api/team/invites", json={"email": "m9@seatsdental.com", "role": "agent"}, headers=h)
    assert r.status_code == 402 and "3 team members" in r.json()["detail"]


def test_phone_minutes_follow_the_plan(client):
    from types import SimpleNamespace

    trial = SimpleNamespace(plan="trial", subscription_status="", voice_minutes_limit=999)
    assert plans.phone_limit(trial) == 30  # no extra minutes on a trial
    starter = SimpleNamespace(plan="starter", subscription_status="active", voice_minutes_limit=0)
    assert plans.phone_limit(starter) == 100
    starter.voice_minutes_limit = 150  # can't go past the plan (extra minutes aren't sold yet)
    assert plans.phone_limit(starter) == 100
    starter.voice_minutes_limit = 60  # a lower budget is kept
    assert plans.phone_limit(starter) == 60
    early = SimpleNamespace(plan="early_access", subscription_status="", voice_minutes_limit=0)
    assert plans.phone_limit(early) == 0  # no cap


def test_trial_end_pauses_only_with_billing_on(client, monkeypatch):
    boss = signup(client, "Ended Dental", "boss@endeddental.com", plan="trial")
    h, slug = boss["headers"], boss["org"]["slug"]
    set_plan(slug, "trial", trial_ends_at=datetime.now(UTC) - timedelta(hours=1))
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "")
    assert client.get("/api/billing", headers=h).json()["answering"]  # no billing: never locked out
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    b = client.get("/api/billing", headers=h).json()
    assert b["status"] == "trial_ended" and not b["answering"] and b["days_left"] == 0
    assert client.get(f"/api/public/{slug}/config").json()["paused"] is True
    r = client.post(f"/api/public/{slug}/ask", json={"question": "Are you open?"})
    assert r.status_code == 403 and "isn't available" in r.json()["detail"]
    x = client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-paused", "From": "+15550400000"}).text
    assert "not available" in x and "<Gather" not in x
    assert client.get("/api/tickets", headers=h).status_code == 200  # the dashboard still works


def test_trial_allows_one_team_member(client):
    boss = signup(client, "Seat Dental", "boss@seatdental.com", plan="trial")
    h = boss["headers"]
    r = client.post(
        "/api/team/invites", json={"email": "one@seatdental.com", "role": "agent", "send_email": False}, headers=h
    )
    assert r.status_code == 201, r.text
    r = client.post(
        "/api/team/invites", json={"email": "two@seatdental.com", "role": "agent", "send_email": False}, headers=h
    )
    assert r.status_code == 402 and "1 team member" in r.json()["detail"]
    assert client.get("/api/billing", headers=h).json()["limits"]["seats"] == 2


def test_early_access_keeps_everything(client):
    boss = signup(client, "Early Dental", "boss@earlydental.com")
    b = client.get("/api/billing", headers=boss["headers"]).json()
    assert b["plan"] == "early_access" and b["status"] == "early_access" and b["answering"]
    assert b["limits"]["minutes"] is None and "invoices" in b["limits"]["features"]


# ---------------- Stripe ----------------
def test_checkout_during_trial_waits_for_trial_end(client, stripe):
    boss = signup(client, "Pay Dental", "boss@paydental.com", plan="trial")
    r = client.post("/api/billing/checkout", json={"plan": "growth", "interval": "year"}, headers=boss["headers"])
    assert r.status_code == 200 and r.json()["url"] == "https://checkout.stripe.test/pay"
    session = next(d for m, p, d in stripe.calls if p == "checkout/sessions")
    assert session["mode"] == "subscription" and session["line_items"][0]["price"].startswith("price_")
    assert "trial_end" in session["subscription_data"]  # no charge until the trial ends
    assert session["success_url"].endswith("#billing?checkout=done")
    price = stripe.prices["askowl_growth_year"]
    assert price["unit_amount"] == 49000 and price["recurring"] == {"interval": "year"}
    # The price is found again next time, not created twice
    client.post("/api/billing/checkout", json={"plan": "growth", "interval": "year"}, headers=boss["headers"])
    assert sum(1 for m, p, d in stripe.calls if (m, p) == ("POST", "prices")) == 1
    assert sum(1 for m, p, d in stripe.calls if p == "customers") == 1  # one customer per business


def test_webhooks_keep_the_plan_in_sync(client, stripe):
    boss = signup(client, "Sync Dental", "boss@syncdental.com", plan="trial")
    h, oid, slug = boss["headers"], _org_id(client, boss["headers"]), boss["org"]["slug"]
    sub = stripe.subscription(oid, "pro", "month")
    done = {"subscription": sub["id"], "customer": "cus_x", "client_reference_id": str(oid)}
    r = _send(client, {"id": "evt_1", "type": "checkout.session.completed", "data": {"object": done}})
    assert r.status_code == 200
    b = client.get("/api/billing", headers=h).json()
    assert b["plan"] == "pro" and b["status"] == "active" and b["interval"] == "month" and b["answering"]
    assert client.get("/api/invoice/audits", headers=h).status_code == 200
    # Payment failed
    sub["status"] = "past_due"
    _send(client, {"id": "evt_2", "type": "customer.subscription.updated", "data": {"object": sub}})
    b = client.get("/api/billing", headers=h).json()
    assert b["status"] == "past_due" and b["answering"]  # grace period
    # Cancelled, paid time over
    sub["status"], sub["current_period_end"] = "canceled", int(time.time()) - 60
    _send(client, {"id": "evt_3", "type": "customer.subscription.deleted", "data": {"object": sub}})
    b = client.get("/api/billing", headers=h).json()
    assert b["status"] == "canceled" and not b["answering"]
    assert client.post(f"/api/public/{slug}/ask", json={"question": "hi"}).status_code == 403


def test_change_plan_and_portal(client, stripe):
    boss = signup(client, "Change Dental", "boss@changedental.com", plan="trial")
    h, oid = boss["headers"], _org_id(client, boss["headers"])
    sub = stripe.subscription(oid, "starter", "month")
    _send(client, {"id": "evt_4", "type": "customer.subscription.created", "data": {"object": sub}})
    assert client.get("/api/billing", headers=h).json()["plan"] == "starter"
    r = client.post("/api/billing/checkout", json={"plan": "pro", "interval": "month"}, headers=h)
    assert r.status_code == 200 and r.json() == {"changed": True, "plan": "pro"}
    assert client.get("/api/billing", headers=h).json()["plan"] == "pro"
    r = client.post("/api/billing/portal", headers=h)
    assert r.status_code == 200 and r.json()["url"].startswith("https://billing.stripe.test")


def test_webhook_rejects_bad_signatures(client, stripe):
    event = {"id": "evt_bad", "type": "customer.subscription.updated", "data": {"object": {}}}
    assert _send(client, event, secret="whsec_wrong").status_code == 400
    r = client.post("/api/billing/webhook", content=b"{}", headers={"Stripe-Signature": "t=1,v1=abc"})
    assert r.status_code == 400


def test_billing_needs_admin_and_setup(client, monkeypatch):
    boss = signup(client, "Nobill Dental", "boss@nobill.com", plan="trial")
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "")
    r = client.post("/api/billing/checkout", json={"plan": "growth", "interval": "month"}, headers=boss["headers"])
    assert r.status_code == 400 and "isn't set up" in r.json()["detail"]
    r = client.post("/api/billing/checkout", json={"plan": "gold", "interval": "month"}, headers=boss["headers"])
    assert r.status_code == 422
    r = client.post("/api/billing/portal", headers=boss["headers"])
    assert r.status_code == 400
