"""AskOwl HQ's CRM: one record per business, notes and follow-ups, tags, and leads from AskOwl's own chat."""

import uuid

import pytest

from app.core import config
from tests.conftest import signup


@pytest.fixture
def boss(client, monkeypatch):
    r = client.post("/api/auth/login", json={"email": "founder@crmowner.com", "password": "correct-horse-1"})
    if r.status_code == 200:
        me = r.json() | {"headers": {"Authorization": f"Bearer {r.json()['token']}"}}
    else:
        me = signup(client, "CRM Owner Co", "founder@crmowner.com")
    monkeypatch.setattr(config, "PLATFORM_ADMINS", frozenset({"founder@crmowner.com"}))
    return me


def _biz(client, name="Corner Dental"):
    return signup(client, name, f"boss-{uuid.uuid4().hex[:8]}@cornerdental.com", plan="trial")


def test_only_hq_admins_see_the_crm(client, boss):
    b = _biz(client)
    oid = b["org"]["id"]
    for path in (f"/api/hq/businesses/{oid}", "/api/hq/leads", "/api/hq/followups"):
        assert client.get(path, headers=b["headers"]).status_code == 404
        assert client.get(path, headers=boss["headers"]).status_code == 200
    r = client.post(f"/api/hq/businesses/{oid}/notes", json={"body": "hi"}, headers=b["headers"])
    assert r.status_code == 404


def test_the_business_record_tells_the_whole_story(client, boss):
    h = boss["headers"]
    b = _biz(client)
    oid = b["org"]["id"]
    rec = client.get(f"/api/hq/businesses/{oid}", headers=h).json()
    assert rec["business"]["stage"] == "New sign-up" and rec["health"]["score"] < 40
    assert "No documents or website imported yet" in rec["health"]["bad"]
    assert [s["done"] for s in rec["setup"]] == [False, False, False, False]
    assert rec["team"][0]["role"] == "owner"

    faq = b"# Cleaning\nA cleaning is $90.\n"
    client.post("/api/documents", files={"files": ("faq.md", faq, "text/markdown")}, headers=b["headers"])
    client.post("/api/ask", json={"question": "How much is a cleaning?"}, headers=b["headers"])  # Try it
    client.get(f"/api/public/{b['org']['slug']}/config", headers={"Origin": "https://cornerdental.com"})
    client.post(f"/api/public/{b['org']['slug']}/ask", json={"question": "How much is a cleaning?"})
    rec = client.get(f"/api/hq/businesses/{oid}", headers=h).json()
    assert rec["business"]["stage"] == "Trial, live"
    assert [s["done"] for s in rec["setup"]][:3] == [True, True, True]
    assert rec["setup"][2]["detail"] == "cornerdental.com"
    assert rec["health"]["score"] >= 70 and rec["health"]["label"] == "Healthy"
    whats = [e["what"] for e in rec["timeline"]]
    assert "Added their first document" in whats and "Chat seen on cornerdental.com" in whats
    assert rec["usage"]["by_channel"]["Website chat"] == 1

    client.post(f"/api/hq/businesses/{oid}/extend-trial", json={"days": 7}, headers=h)
    whats = [e["what"] for e in client.get(f"/api/hq/businesses/{oid}", headers=h).json()["timeline"]]
    assert "Trial extended by 7 days" in whats


def test_notes_follow_ups_and_tags(client, boss):
    h = boss["headers"]
    oid = _biz(client, "Follow Up Salon")["org"]["id"]
    note = client.post(f"/api/hq/businesses/{oid}/notes", json={"body": "Owner prefers WhatsApp."}, headers=h)
    assert note.status_code == 201 and note.json()["kind"] == "note"
    task = client.post(
        f"/api/hq/businesses/{oid}/notes", json={"body": "Call about phone setup", "due": "2026-01-05"}, headers=h
    ).json()
    assert task["kind"] == "task" and not task["done"]
    ups = client.get("/api/hq/followups", headers=h).json()["followups"]
    mine = next(f for f in ups if f["id"] == task["id"])
    assert mine["about"] == "Follow Up Salon" and mine["overdue"]
    assert client.patch(f"/api/hq/notes/{task['id']}", json={"done": True}, headers=h).json()["done"]
    assert all(f["id"] != task["id"] for f in client.get("/api/hq/followups", headers=h).json()["followups"])

    rec = client.get(f"/api/hq/businesses/{oid}", headers=h).json()
    assert rec["notes"][0]["body"] == "Owner prefers WhatsApp." and rec["tasks"][0]["done"]
    assert client.delete(f"/api/hq/notes/{rec['notes'][0]['id']}", headers=h).status_code == 204

    tags = client.put(f"/api/hq/businesses/{oid}/tags", json={"tags": ["VIP", "vip", "Spanish, phone"]}, headers=h)
    assert tags.json()["tags"] == ["VIP", "Spanish phone"]
    assert client.get(f"/api/hq/businesses/{oid}", headers=h).json()["business"]["tags"] == ["VIP", "Spanish phone"]


def test_leads_from_the_homepage_chat(client, boss, monkeypatch):
    h = boss["headers"]
    home = signup(client, "AskOwl Home Co", f"home-{uuid.uuid4().hex[:8]}@askowl.test")
    monkeypatch.setattr(config, "DEMO_BUSINESS", home["org"]["slug"])
    slug = home["org"]["slug"]
    a = client.post(f"/api/public/{slug}/ask", json={"question": "Can you set this up for my clinic?"}).json()
    email = f"lead-{uuid.uuid4().hex[:6]}@clinic.com"
    r = client.post(
        f"/api/public/{slug}/tickets/{a['ticket_id']}/contact",
        json={"name": "Dr. Rao", "contact": email, "key": a.get("contact_key", "")},
    )
    assert r.status_code in (200, 204), r.text
    leads = client.get("/api/hq/leads", headers=h).json()
    lead = next(x for x in leads["leads"] if x["contact"] == email)
    assert leads["enabled"] and lead["name"] == "Dr. Rao" and lead["signed_up_as"] == ""

    signup(client, "Rao Clinic", email)  # the lead signs up: HQ shows it
    lead = next(x for x in client.get("/api/hq/leads", headers=h).json()["leads"] if x["contact"] == email)
    assert lead["signed_up_as"] == "Rao Clinic"

    n = client.post(f"/api/hq/leads/{lead['id']}/notes", json={"body": "Send pricing", "due": "2030-01-01"}, headers=h)
    assert n.status_code == 201
    assert client.get(f"/api/hq/leads/{lead['id']}/notes", headers=h).json()["notes"][0]["body"] == "Send pricing"
    ups = client.get("/api/hq/followups", headers=h).json()["followups"]
    assert any(f["lead_id"] == lead["id"] and f["about"] == "Dr. Rao" for f in ups)
    # a ticket that isn't a homepage lead can't be used
    other = _biz(client, "Not A Lead Co")
    t = client.post("/api/ask", json={"question": "hi"}, headers=other["headers"]).json()
    assert client.post(f"/api/hq/leads/{t['ticket_id']}/notes", json={"body": "x"}, headers=h).status_code == 404
