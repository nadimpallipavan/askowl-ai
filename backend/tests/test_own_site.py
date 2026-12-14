"""Importing this server's own homepage: read from the app itself, never opening other private addresses."""

import httpx
import pytest

from app.core import config
from app.services import own_site, site_import


@pytest.fixture
def own(monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_BASE_URL", "https://askowl.example")
    monkeypatch.setattr(config, "INTERNAL_BASE_URL", "http://127.0.0.1:8000")
    monkeypatch.setattr(config, "SITE_IMPORT_ALLOW_PRIVATE", False)


def test_own_address_is_recognised(own):
    assert own_site.is_own("https://askowl.example/")
    assert own_site.is_own("https://www.askowl.example/pricing")
    assert not own_site.is_own("https://askowl.example:8443/")
    assert not own_site.is_own("https://evil-askowl.example/")
    assert not own_site.is_own("https://askowl.example.evil.com/")


def test_only_public_pages(own):
    assert own_site.is_public_page("https://askowl.example/")
    assert own_site.is_public_page("https://askowl.example/privacy/")
    for path in ("/api/info", "/api/tickets", "/voice/x/incoming", "/app/", "/app", "/docs", "/openapi.json"):
        assert not own_site.is_public_page("https://askowl.example" + path)


def test_import_reads_own_pages_from_inside(own):
    seen = []

    def handler(request: httpx.Request):
        seen.append((str(request.url), request.headers.get("host"), request.headers.get("x-forwarded-proto")))
        if request.url.path == "/":
            return httpx.Response(301, headers={"location": "https://askowl.example/home/"})
        return httpx.Response(200, html="<html><title>Home</title><main><p>Plans start at $19.</p></main></html>")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        page = site_import.fetch(client, "https://askowl.example/", same_site="askowl.example")
    assert page.status == 200 and b"$19" in page.data
    assert page.url == "https://askowl.example/home"  # stored under the public address
    assert seen[0] == ("http://127.0.0.1:8000/", "askowl.example", "https")
    assert seen[1][0] == "http://127.0.0.1:8000/home"


def test_own_private_pages_and_other_private_addresses_stay_blocked(own):
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as client:
        with pytest.raises(site_import.SiteImportError):
            site_import.fetch(client, "https://askowl.example/api/tickets")
        with pytest.raises(site_import.SiteImportError, match="private or internal"):
            site_import.fetch(client, "http://127.0.0.1:8000/")
        with pytest.raises(site_import.SiteImportError, match="private or internal"):
            site_import.fetch(client, "http://localhost/")


def test_slash_only_redirect_does_not_loop(own):
    def handler(request: httpx.Request):
        if not request.url.path.endswith("/"):
            return httpx.Response(307, headers={"location": request.url.path + "/"})
        return httpx.Response(200, html="<p>Privacy policy text.</p>")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        page = site_import.fetch(client, "https://askowl.example/privacy", same_site="askowl.example")
    assert page.status == 200 and page.url == "https://askowl.example/privacy/"
