"""Phone numbers from AskOwl: search, get, release (with a stand-in for Telnyx's API)."""

import pytest

from app.core import config
from app.services import numbers
from tests.conftest import set_plan, signup


class FakeTelnyx:
    """Answers the Telnyx calls AskOwl makes and remembers them."""

    def __init__(self):
        self.calls, self.apps, self.owned, self.n = [], {}, {}, 0
        self.order_status = "success"
        self.inventory = [
            self._avail("+12125550101", "1.00"),
            self._avail("+12125550102", "1.00"),
            self._avail("+12125550199", "25.00"),  # too expensive: never offered
            self._avail("+12125550103", "1.00", voice=False),  # no voice: never offered
        ]

    @staticmethod
    def _avail(number, monthly, voice=True):
        return {
            "phone_number": number,
            "region_information": [
                {"region_type": "rate_center", "region_name": "NEW YORK"},
                {"region_type": "state", "region_name": "NY"},
            ],
            "cost_information": {"monthly_cost": monthly, "upfront_cost": "1.00", "currency": "USD"},
            "features": [{"name": "sms"}] + ([{"name": "voice"}] if voice else []),
        }

    def _id(self):
        self.n += 1
        return str(1000 + self.n)

    def __call__(self, method, path, json=None, params=None):
        self.calls.append((method, path, json or params))
        if path == "available_phone_numbers":
            return {"data": self.inventory}
        if path == "texml_applications" and method == "POST":
            app_id = self._id()
            self.apps[app_id] = json
            return {"data": {"id": app_id}}
        if path.startswith("texml_applications/") and method == "DELETE":
            self.apps.pop(path.split("/")[1])
            return {"data": {}}
        if path == "number_orders":
            number = json["phone_numbers"][0]["phone_number"]
            if self.order_status != "failure":
                self.owned[self._id()] = {"number": number, "connection_id": json["connection_id"]}
            return {"data": {"id": "ord_" + self._id(), "status": self.order_status,
                             "phone_numbers": [{"phone_number": number, "status": self.order_status}]}}  # fmt: skip
        if path.startswith("number_orders/"):
            return {"data": {"status": "success", "phone_numbers": []}}
        if path == "phone_numbers" and method == "GET":
            want = params["filter[phone_number]"]
            return {"data": [{"id": k} for k, v in self.owned.items() if v["number"] == want]}
        if path.startswith("phone_numbers/") and method == "DELETE":
            self.owned.pop(path.split("/")[1])
            return {"data": {}}
        raise AssertionError(f"unexpected Telnyx call {method} {path}")


@pytest.fixture
def telnyx(monkeypatch):
    fake = FakeTelnyx()
    monkeypatch.setattr(numbers, "telnyx", fake)
    monkeypatch.setattr(config, "TELNYX_API_KEY", "KEY_test")
    return fake


def test_off_without_a_key(client, monkeypatch):
    monkeypatch.setattr(config, "TELNYX_API_KEY", "")
    boss = signup(client, "No Key Dental", "boss@nokeydental.com")
    n = client.get("/api/numbers", headers=boss["headers"]).json()
    assert n["enabled"] is False and n["numbers"] == [] and n["allowed"] == 1
    r = client.get("/api/numbers/search?area_code=212", headers=boss["headers"])
    assert r.status_code == 400 and "aren't set up" in r.json()["detail"]


def test_search_offers_only_safe_numbers(client, telnyx):
    boss = signup(client, "Search Dental", "boss@searchdental.com")
    r = client.get("/api/numbers/search?area_code=212", headers=boss["headers"])
    assert r.status_code == 200, r.text
    found = r.json()["numbers"]
    assert [f["number"] for f in found] == ["+12125550101", "+12125550102"]
    assert found[0]["display"] == "(212) 555-0101" and found[0]["city"] == "New York" and found[0]["region"] == "NY"
    sent = telnyx.calls[-1][2]
    assert sent["filter[national_destination_code]"] == "212" and sent["filter[phone_number_type]"] == "local"
    # Bad input never reaches Telnyx
    for q in ("area_code=12", "area_code=112", "", "country=GB&area_code=212"):
        assert client.get(f"/api/numbers/search?{q}", headers=boss["headers"]).status_code == 400
    r = client.get("/api/numbers/search?city=Austin&region=tx", headers=boss["headers"])
    assert r.status_code == 200 and telnyx.calls[-1][2]["filter[administrative_area]"] == "TX"


def test_get_a_number_sets_up_the_line(client, telnyx):
    boss = signup(client, "Line Dental", "boss@linedental.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    body = {"phone_number": "+12125550101", "city": "New York", "region": "NY"}
    r = client.post("/api/numbers", json=body, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active" and r.json()["display"] == "(212) 555-0101"
    # One voice app for this business, pointing at its own call addresses, carrier caller checks on
    ((app_id, app),) = telnyx.apps.items()
    assert app["voice_url"].endswith(f"/voice/{slug}/incoming")
    assert app["status_callback"].endswith(f"/voice/{slug}/status")
    assert app["inbound"]["shaken_stir_enabled"] is True
    (owned,) = telnyx.owned.values()
    assert owned == {"number": "+12125550101", "connection_id": app_id}
    s = client.get("/api/settings", headers=h).json()
    assert s["voice_provider"] == "telnyx"
    n = client.get("/api/numbers", headers=h).json()
    assert [x["number"] for x in n["numbers"]] == ["+12125550101"]
    assert client.get("/api/billing", headers=h).json()["usage"]["numbers"] == 1
    # The plan includes one: a second is refused before anything is bought
    before = len(telnyx.calls)
    r = client.post("/api/numbers", json={"phone_number": "+12125550102"}, headers=h)
    assert r.status_code == 400 and "includes 1 phone number" in r.json()["detail"]
    assert len(telnyx.calls) == before
    # Only numbers in the right shape
    assert client.post("/api/numbers", json={"phone_number": "12125550102"}, headers=h).status_code == 400


def test_pro_gets_three_and_release_cleans_up(client, telnyx):
    boss = signup(client, "Pro Lines Dental", "boss@prolines.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    set_plan(slug, "pro", subscription_status="active")
    ids = []
    for num in ("+12125550101", "+12125550102", "+13125550100"):
        r = client.post("/api/numbers", json={"phone_number": num}, headers=h)
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    assert len(telnyx.apps) == 1  # all three share the business's voice app
    assert client.post("/api/numbers", json={"phone_number": "+13125550101"}, headers=h).status_code == 400
    for i in ids:
        r = client.delete(f"/api/numbers/{i}", headers=h)
        assert r.status_code == 200 and r.json()["status"] == "released"
    assert telnyx.owned == {} and telnyx.apps == {}  # numbers returned, voice app deleted with the last one
    assert client.get("/api/numbers", headers=h).json()["numbers"] == []
    assert client.delete(f"/api/numbers/{ids[0]}", headers=h).status_code == 400  # already gone


def test_failed_order_and_daily_limit(client, telnyx, monkeypatch):
    boss = signup(client, "Busy Dental", "boss@busydental.com")
    h, slug = boss["headers"], boss["org"]["slug"]
    set_plan(slug, "pro", subscription_status="active")
    telnyx.order_status = "failure"
    r = client.post("/api/numbers", json={"phone_number": "+12125550101"}, headers=h)
    assert r.status_code == 400 and "Pick another" in r.json()["detail"]
    shown = client.get("/api/numbers", headers=h).json()["numbers"]
    assert shown[0]["status"] == "failed"
    assert client.delete(f"/api/numbers/{shown[0]['id']}", headers=h).status_code == 200  # removed, no Telnyx call
    telnyx.order_status = "success"
    monkeypatch.setattr(config, "PHONE_ORDERS_PER_DAY", 2)
    assert client.post("/api/numbers", json={"phone_number": "+12125550102"}, headers=h).status_code == 200
    r = client.post("/api/numbers", json={"phone_number": "+12125550103"}, headers=h)
    assert r.status_code == 400 and "tomorrow" in r.json()["detail"]


def test_server_cap_and_pending_orders(client, telnyx, monkeypatch):
    boss = signup(client, "Cap Dental", "boss@capdental.com")
    h = boss["headers"]
    telnyx.order_status = "pending"
    r = client.post("/api/numbers", json={"phone_number": "+12125550101"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "pending"
    n = client.get("/api/numbers", headers=h).json()  # checks the order with Telnyx
    assert n["numbers"][0]["status"] == "active"
    other = signup(client, "Cap Dental 2", "boss@capdental2.com")
    monkeypatch.setattr(config, "PHONE_SERVER_MAX", 1)
    r = client.post("/api/numbers", json={"phone_number": "+12125550102"}, headers=other["headers"])
    assert r.status_code == 400 and "paused" in r.json()["detail"]


def test_agents_and_other_businesses_cant_touch_numbers(client, telnyx):
    boss = signup(client, "Owner Lines", "boss@ownerlines.com")
    h = boss["headers"]
    row = client.post("/api/numbers", json={"phone_number": "+12125550101"}, headers=h).json()
    inv = client.post("/api/team/invites", json={"email": "agent@ownerlines.com", "role": "agent"}, headers=h).json()
    token = inv["link"].split("#invite=")[1]
    j = client.post(f"/api/invites/{token}/accept", json={"name": "Agent", "password": "agent-pass-123"}).json()
    agent = {"Authorization": f"Bearer {j['token']}"}
    seen = client.get("/api/numbers", headers=agent).json()
    assert seen["can_manage"] is False and len(seen["numbers"]) == 1  # agents see the number
    assert client.get("/api/numbers/search?area_code=212", headers=agent).status_code == 403
    assert client.post("/api/numbers", json={"phone_number": "+12125550102"}, headers=agent).status_code == 403
    assert client.delete(f"/api/numbers/{row['id']}", headers=agent).status_code == 403
    stranger = signup(client, "Stranger Lines", "boss@strangerlines.com")
    assert client.delete(f"/api/numbers/{row['id']}", headers=stranger["headers"]).status_code == 400
    assert len(telnyx.owned) == 1


def test_paused_business_cant_get_a_number(client, telnyx, monkeypatch):
    from datetime import UTC, datetime, timedelta

    boss = signup(client, "Paused Lines", "boss@pausedlines.com", plan="trial")
    set_plan(boss["org"]["slug"], "trial", trial_ends_at=datetime.now(UTC) - timedelta(hours=1))
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    r = client.post("/api/numbers", json={"phone_number": "+12125550101"}, headers=boss["headers"])
    assert r.status_code == 400 and "Billing" in r.json()["detail"]
    assert telnyx.owned == {}


def test_telnyx_errors_are_plain(monkeypatch):
    import httpx

    monkeypatch.setattr(config, "TELNYX_API_KEY", "KEY_test")

    def fake_request(method, url, **kw):
        assert kw["headers"]["Authorization"] == "Bearer KEY_test"
        return httpx.Response(422, json={"errors": [{"title": "Invalid", "detail": "Number is no longer available."}]})

    monkeypatch.setattr(httpx, "request", fake_request)
    with pytest.raises(numbers.NumberError, match="no longer available"):
        numbers.telnyx("POST", "number_orders", json={})


def test_usage_hides_carrier_and_cost_with_an_askowl_number(client, telnyx):
    boss = signup(client, "Brand Lines", "boss@brandlines.com")
    h = boss["headers"]
    u = client.get("/api/voice/usage", headers=h).json()
    assert "month_cost" in u and "askowl_numbers" not in u  # own carrier: they pay it, so they see it
    client.post("/api/numbers", json={"phone_number": "+12125550101"}, headers=h)
    u = client.get("/api/voice/usage", headers=h).json()
    assert u["askowl_numbers"] == 1 and "month_minutes" in u
    assert not {"provider", "cost_per_minute", "month_cost"} & set(u)


# ---------------- businesses that stop paying ----------------
def _paused_business(client, telnyx, monkeypatch, name, email_addr, ended_days_ago):
    from datetime import UTC, datetime, timedelta

    boss = signup(client, name, email_addr, plan="trial")
    h, slug = boss["headers"], boss["org"]["slug"]
    assert client.post("/api/numbers", json={"phone_number": "+12125550101"}, headers=h).status_code == 200
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")  # billing on: trials can end
    set_plan(slug, "trial", trial_ends_at=datetime.now(UTC) - timedelta(days=ended_days_ago))
    return h, slug


def _sweep(now=None):
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        return numbers.sweep(db, now)


def test_paused_business_is_warned_then_its_number_released(client, telnyx, monkeypatch, mail):
    from datetime import UTC, datetime, timedelta

    h, slug = _paused_business(client, telnyx, monkeypatch, "Lapsed Dental", "boss@lapseddental.com", 1)
    # Day 1 of 30: nothing yet, but the dashboard shows the date
    n = client.get("/api/numbers", headers=h).json()
    release = datetime.fromisoformat(n["release_on"])
    assert 28 <= (release - datetime.now(UTC)).days <= 29
    before = _sweep()
    assert before["warned"] == 0 and before["released"] == 0 and len(telnyx.owned) == 1
    # A week before: one warning email, only once
    warn_day = release - timedelta(days=6)
    assert _sweep(warn_day)["warned"] == 1
    assert _sweep(warn_day + timedelta(hours=1))["warned"] == 0
    sent = [m for m in mail.sent if m["To"] == "boss@lapseddental.com"]
    assert len(sent) == 1 and "choose a plan by" in sent[0]["Subject"].lower()
    assert "(212) 555-0101" in sent[0].get_body(("plain",)).get_content()
    # The day it's due: released at Telnyx, voice app deleted, owner told
    done = _sweep(release + timedelta(minutes=1))
    assert done["released"] == 1 and telnyx.owned == {} and telnyx.apps == {}
    assert client.get("/api/numbers", headers=h).json()["numbers"] == []
    sent = [m for m in mail.sent if m["To"] == "boss@lapseddental.com"]
    assert len(sent) == 2 and "was released" in sent[1]["Subject"]
    assert _sweep(release + timedelta(days=1))["released"] == 0  # nothing left to do


def test_paying_again_keeps_the_number(client, telnyx, monkeypatch, mail):
    from datetime import UTC, datetime, timedelta

    h, slug = _paused_business(client, telnyx, monkeypatch, "Back Dental", "boss@backdental.com", 25)
    assert _sweep()["warned"] == 1  # 5 days left
    set_plan(slug, "growth", subscription_status="active", current_period_end=datetime.now(UTC) + timedelta(days=30))
    assert client.get("/api/numbers", headers=h).json()["release_on"] is None
    assert _sweep(datetime.now(UTC) + timedelta(days=10)) == {"warned": 0, "released": 0, "failed": 0}
    assert len(telnyx.owned) == 1
    from app.db.models import Organization, PhoneNumber
    from app.db.session import SessionLocal

    with SessionLocal() as db:  # the old warning is forgotten, so a later pause warns again
        org = db.query(Organization).filter(Organization.slug == slug).one()
        rows = db.query(PhoneNumber).filter(PhoneNumber.org_id == org.id).all()
        assert rows and all(p.warned_at is None for p in rows)


def test_release_failure_is_retried(client, telnyx, monkeypatch):
    from datetime import UTC, datetime, timedelta

    h, slug = _paused_business(client, telnyx, monkeypatch, "Retry Dental", "boss@retrydental.com", 31)
    real = numbers.telnyx

    def down(method, path, json=None, params=None):
        raise numbers.NumberError("Couldn't reach the phone company.")

    monkeypatch.setattr(numbers, "telnyx", down)
    assert _sweep()["failed"] >= 1
    assert client.get("/api/numbers", headers=h).json()["numbers"][0]["status"] == "active"  # put back
    monkeypatch.setattr(numbers, "telnyx", real)
    assert _sweep(datetime.now(UTC) + timedelta(hours=1))["released"] >= 1
    assert client.get("/api/numbers", headers=h).json()["numbers"] == []


def test_no_billing_means_no_release(client, telnyx, monkeypatch):
    from datetime import UTC, datetime, timedelta

    h, slug = _paused_business(client, telnyx, monkeypatch, "Free Dental", "boss@freedental.com", 60)
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "")  # billing off: nobody is ever paused
    assert client.get("/api/numbers", headers=h).json()["release_on"] is None
    _sweep(datetime.now(UTC) + timedelta(days=90))
    assert client.get("/api/numbers", headers=h).json()["numbers"][0]["status"] == "active"
