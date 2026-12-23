"""Document tips on upload, and HQ's view of whether AskOwl is working for each business."""

import io
import uuid

from app.core import config
from tests.conftest import signup


def _owner(client):
    return signup(client, "Tips Bakery", f"owner-{uuid.uuid4().hex[:8]}@tipsbakery.com", plan="trial")


def _upload(client, h, name, data):
    r = client.post("/api/documents", headers=h, files={"files": (name, io.BytesIO(data), "text/plain")})
    assert r.status_code == 201, r.text
    return r.json()["added"][0]


def test_uploads_get_plain_tips(client):
    h = _owner(client)["headers"]
    long_flat = ("We bake bread every morning and sell cakes, cookies and pies at fair prices. " * 30).encode()
    d = _upload(client, h, "about.txt", long_flat)
    assert any("headings" in t for t in d["tips"])
    assert any("very short" in t for t in _upload(client, h, "tiny.txt", b"Open daily.")["tips"])
    good = b"# Bakery\n\n## Prices\nA loaf is $6.\n\n## Hours\nOpen 7am to 3pm every day except Monday.\n"
    assert _upload(client, h, "faq.md", good)["tips"] == []
    again = _upload(client, h, "faq.md", good)
    assert any("already have a document with this name" in t for t in again["tips"])
    listed = {x["id"]: x for x in client.get("/api/documents", headers=h).json()}
    assert listed[d["id"]]["tips"] == d["tips"]


def test_hq_shows_whether_each_business_is_working(client, monkeypatch):
    admin = signup(client, "HQ Runner", f"runner-{uuid.uuid4().hex[:6]}@askowlhq.com")
    monkeypatch.setattr(config, "PLATFORM_ADMINS", frozenset({admin["user"]["email"]}))
    fresh = _owner(client)
    rows = {r["id"]: r for r in client.get("/api/hq/businesses", headers=admin["headers"]).json()["businesses"]}
    row = rows[fresh["org"]["id"]]
    assert row["verdict"] == "not_started" and row["steps_done"] == 1  # email confirmed only
    assert row["next_step"] == "Knowledge added" and [s["key"] for s in row["steps"]][0] == "email_verified"

    h = fresh["headers"]
    _upload(client, h, "faq.md", b"# Bakery\n\n## Prices\nA loaf is $6.\n")
    client.post("/api/ask", json={"question": "How much is a loaf?"}, headers=h)  # checked in Try it
    rows = {r["id"]: r for r in client.get("/api/hq/businesses", headers=admin["headers"]).json()["businesses"]}
    row = rows[fresh["org"]["id"]]
    assert row["verdict"] == "setting_up" and row["steps_done"] == 3 and row["next_step"] == "Chat on their website"
    summary = client.get("/api/hq/summary", headers=admin["headers"]).json()
    assert set(summary["health_counts"]) == {"working", "setting_up", "not_started", "problem"}
