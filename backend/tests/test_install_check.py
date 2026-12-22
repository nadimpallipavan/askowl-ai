"""'Check my website': finds the chat code, explains common mistakes, never opens private addresses."""

import httpx

from app.services import research
from tests.conftest import signup

_REAL_CLIENT = httpx.Client
SNIPPET = '<script src="https://x.example/widget/widget.js" data-business="{slug}" defer></script>'


def _serve(monkeypatch, html: str, status: int = 200):
    monkeypatch.setattr(research, "_check_public", lambda url: None)
    def client(*a, **kw):
        kw["transport"] = httpx.MockTransport(lambda req: httpx.Response(status, text=html))
        return _REAL_CLIENT(*a, **kw)

    monkeypatch.setattr(httpx, "Client", client)


def test_install_check_results(client, monkeypatch):
    boss = signup(client, "Check Cafe", "boss@checkcafe.com")
    slug, h = boss["org"]["slug"], boss["headers"]

    def check(html, status=200):
        _serve(monkeypatch, html, status)
        r = client.post("/api/settings/install-check", headers=h, json={"url": "www.checkcafe.com"})
        assert r.status_code == 200, r.text
        return r.json()

    assert check("<html>" + SNIPPET.format(slug=slug) + "</html>")["status"] == "found"
    assert check("<html><p>Welcome</p></html>")["status"] == "missing"
    pasted = '<p>&lt;script src="/widget/widget.js" data-business="x"&gt;&lt;/script&gt;</p>'
    assert check(pasted)["status"] == "as_text"
    assert check(SNIPPET.format(slug="someone-else"))["status"] == "other_business"
    assert check("gone", 404)["status"] == "error"


def test_install_check_refuses_private_addresses(client):
    boss = signup(client, "Private Cafe", "boss@privatecafe.com")
    org_h = boss["headers"]
    for url in ("http://127.0.0.1:9/", "http://10.0.0.5/", "http://169.254.169.254/latest/meta-data/"):
        r = client.post("/api/settings/install-check", headers=org_h, json={"url": url})
        assert r.json()["status"] == "error", url
    assert client.post("/api/settings/install-check", json={"url": "a.com"}).status_code == 401
