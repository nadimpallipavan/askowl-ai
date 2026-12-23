"""Going live: AskOwl's own FAQ powers the homepage chat, and the dashboard can tell when a business's
chat is on its website."""

import uuid
from datetime import UTC, datetime, timedelta

from app.core import config
from app.db.models import Document, Organization
from app.db.session import SessionLocal
from app.services import install, site_faq
from tests.conftest import signup


def test_the_askowl_faq_is_added_once_and_refreshed_when_it_changes(client, monkeypatch, tmp_path):
    boss = signup(client, "AskOwl Home", f"boss-{uuid.uuid4().hex[:8]}@askowlhome.com")
    slug = boss["org"]["slug"]
    monkeypatch.setattr(config, "DEMO_BUSINESS", slug)
    faq = tmp_path / "faq.md"
    faq.write_text("# Plans and prices\nStarter is $19 a month.\n\n# Free trial\nEvery business gets 14 days free.\n")
    monkeypatch.setattr(site_faq, "FAQ", faq)
    with SessionLocal() as db:
        assert site_faq.sync(db) == "added"
        assert site_faq.sync(db) == "unchanged"  # a restart doesn't add it again
    a = client.post("/api/ask", json={"question": "How much is the Starter plan?"}, headers=boss["headers"]).json()
    assert "$19" in a["answer"]

    faq.write_text("# Plans and prices\nStarter is $25 a month.\n\n# Free trial\nEvery business gets 14 days free.\n")
    with SessionLocal() as db:
        assert site_faq.sync(db) == "updated"
        org = db.query(Organization).filter(Organization.slug == slug).one()
        docs = db.query(Document).filter(Document.org_id == org.id, Document.filename == site_faq.FILENAME).all()
    assert len(docs) == 1
    a = client.post("/api/ask", json={"question": "How much is the Starter plan?"}, headers=boss["headers"]).json()
    assert "$25" in a["answer"] and "$19" not in a["answer"]


def test_no_demo_business_means_nothing_is_touched(monkeypatch):
    monkeypatch.setattr(config, "DEMO_BUSINESS", "")
    with SessionLocal() as db:
        assert site_faq.sync(db) == "off"
    monkeypatch.setattr(config, "DEMO_BUSINESS", "no-such-business-xyz")
    with SessionLocal() as db:
        assert site_faq.sync(db) == "off"


def test_the_dashboard_sees_when_the_chat_is_on_their_website(client):
    boss = signup(client, "Live Bakery", f"boss-{uuid.uuid4().hex[:8]}@livebakery.com")
    slug, h = boss["org"]["slug"], boss["headers"]
    assert client.get("/api/settings", headers=h).json()["widget_host"] == ""
    assert client.get("/api/stats", headers=h).json()["install"] == {
        "widget_host": "",
        "widget_seen_at": None,
        "phone": False,
    }
    # AskOwl's own sample page and local testing don't count
    client.get(f"/api/public/{slug}/config", headers={"Origin": config.PUBLIC_BASE_URL})
    client.get(f"/api/public/{slug}/config", headers={"Referer": "http://localhost:3000/"})
    assert client.get("/api/settings", headers=h).json()["widget_host"] == ""

    client.get(f"/api/public/{slug}/config", headers={"Origin": "https://www.livebakery.com"})
    s = client.get("/api/settings", headers=h).json()
    assert s["widget_host"] == "www.livebakery.com" and s["widget_seen_at"]
    assert client.get("/api/stats", headers=h).json()["install"]["widget_host"] == "www.livebakery.com"

    client.get(f"/api/public/{slug}/config", headers={"Origin": "javascript:alert(1)"})  # junk is ignored
    assert client.get("/api/settings", headers=h).json()["widget_host"] == "www.livebakery.com"


def test_page_views_dont_write_every_time():
    org = Organization(name="x", slug="x", widget_seen_host="", widget_seen_at=None)

    class FakeDb:
        commits = 0

        def commit(self):
            FakeDb.commits += 1

    now = datetime.now(UTC)
    install.seen(FakeDb(), org, "https://shop.example.com", "", now)
    install.seen(FakeDb(), org, "https://shop.example.com", "", now + timedelta(minutes=1))
    assert FakeDb.commits == 1
    install.seen(FakeDb(), org, "https://shop.example.com", "", now + timedelta(minutes=6))
    assert FakeDb.commits == 2


def test_homepage_chat_presents_askowl_to_new_customers(client, monkeypatch):
    boss = signup(client, "askowl", f"boss-{uuid.uuid4().hex[:8]}@askowlsite.com")
    slug = boss["org"]["slug"]
    monkeypatch.setattr(config, "DEMO_BUSINESS", slug)
    client.put("/api/settings/intake", headers=boss["headers"],
               json={"questions": [{"label": "What's your account number?", "kind": "text", "required": True}]})
    with SessionLocal() as db:
        site_faq.sync(db)
    cfg = client.get(f"/api/public/{slug}/config").json()
    assert cfg["name"] == "AskOwl" and "AskOwl's assistant" in cfg["greeting"]
    assert [q["label"] for q in cfg["intake"]] == ["What kind of business do you run?"]  # no account number
    assert not cfg["intake"][0]["required"]
    a = client.post(f"/api/public/{slug}/ask", json={"question": "how do I sign up"}).json()
    assert "/app/#signup" in a["answer"] and "{signup_url}" not in a["answer"]
    a = client.post(f"/api/public/{slug}/ask", json={"question": "can customers book appointments?"}).json()
    assert not a.get("booking") and "free times" in a["answer"]  # asking about the feature, not booking


def test_every_way_of_asking_to_sign_up_gets_the_steps(client, monkeypatch):
    boss = signup(client, "askowl", f"boss-{uuid.uuid4().hex[:8]}@askowlsignup.com")
    slug = boss["org"]["slug"]
    monkeypatch.setattr(config, "DEMO_BUSINESS", slug)
    with SessionLocal() as db:
        site_faq.sync(db)
    for q in ("how can i egister", "how do i regster", "registration", "create account", "how to join", "signup",
              "how can i singup", "can i try it", "how i can use it", "i want to take u service"):  # fmt: skip
        a = client.post(f"/api/public/{slug}/ask", json={"question": q}).json()
        assert not a["handoff"] and "/app/#signup" in a["answer"], q
