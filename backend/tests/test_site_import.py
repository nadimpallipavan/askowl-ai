"""Import from your website: same site only, robots.txt, sitemap, clean text, updates instead of copies."""

import pathlib
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.core import config
from app.db import session
from app.db.models import Document, Organization, SiteImport
from app.services import rag, site_import
from tests.conftest import signup
from tests.test_team import _join

PDF = (pathlib.Path(__file__).resolve().parents[2] / "docs/samples/FreshCart Wholesale FAQ - sample.pdf").read_bytes()

NAV = """<header><nav><a href="/">Home</a> <a href="/about">About us</a> <a href="/services">Services</a>
<a href="/contact">Contact</a></nav></header>"""
FOOTER = """<footer><p>© 2026 BrightSmile Dental. All rights reserved.</p><a href="/privacy">Privacy</a></footer>"""


def page(title: str, main: str, extra_head: str = "") -> bytes:
    return f"""<!doctype html><html><head><title>{title}</title>{extra_head}
<script>var tracking = "do not import me";</script><style>.x{{color:red}}</style></head>
<body>{NAV}<main>{main}</main>{FOOTER}</body></html>""".encode()


def site(base: str, services_price: str = "$299") -> dict:
    return {
        "/robots.txt": ("text/plain", f"User-agent: *\nDisallow: /private\nSitemap: {base}/sitemap.xml\n".encode()),
        "/sitemap.xml": (
            "application/xml",
            f"<urlset><url><loc>{base}/</loc></url><url><loc>{base}/faq</loc></url></urlset>".encode(),
        ),
        "/": (
            "text/html",
            page(
                "BrightSmile Dental",
                """<h1>Welcome to BrightSmile Dental</h1>
<p>We are a family dental practice in Boston caring for patients of all ages since 2009.</p>
<p>New patients are always welcome and we accept most insurance plans.</p>
<a href="/services#prices">Prices</a> <a href="/about/">About</a> <a href="https://facebook.com/brightsmile">Facebook</a>
<a href="mailto:hi@brightsmile.test">Email</a> <a href="/logo.png">Logo</a>
<a href="/price-list.pdf">Price list (PDF)</a>
<a href="/calendar?month=1">Calendar</a> <a href="/private/staff">Staff</a> <a href="/old-page">Old page</a>
<a href="/team-only">Team</a> <a href="/app">App</a> <a href="/broken">Broken</a>""",
            ),
        ),
        "/about": (
            "text/html",
            page(
                "About BrightSmile",
                """<h1>About us</h1><p>Dr. Maya Chen founded BrightSmile Dental in 2009 after ten years at
Boston Children's Hospital.</p><h2>Our team</h2><p>Four dentists, six hygienists and a friendly front desk team.</p>
<h2>Parking</h2><p>Free parking is available behind the building on Elm Street for all patients.</p>""",
            ),
        ),
        "/services": (
            "text/html",
            page(
                "Services and prices",
                f"""<h1>Services</h1><p>Everything you need for a healthy smile, all in one place in Boston.</p>
<h2>Cleaning</h2><p>A cleaning and check-up takes 45 minutes and costs $120 without insurance.</p>
<h2>Whitening</h2><p>In-office teeth whitening takes one hour and costs {services_price}.</p>
<ul><li>Results last up to two years</li><li>Safe for sensitive teeth</li></ul>""",
            ),
        ),
        "/contact": (
            "text/html",
            page(
                "Contact",
                """<h1>Contact us</h1><p>Call 617-555-0100. We are open Monday to Friday 8am to 6pm and Saturday
9am to 1pm. Closed on Sundays and public holidays.</p><table><tr><th>Day</th><th>Hours</th></tr>
<tr><td>Monday</td><td>8am-6pm</td></tr></table>""",
            ),
        ),
        "/faq": (
            "text/html",
            page(
                "FAQ",
                """<h1>Frequently asked questions</h1><h2>Do you see children?</h2><p>Yes, we see children from
age two, and the first visit for children under five is free.</p><h2>Do you offer payment plans?</h2>
<p>Yes, treatments over $500 can be paid in six monthly payments with no interest.</p>""",
            ),
        ),
        "/team-only": (
            "text/html",
            page(
                "Team",
                "<p>Internal schedule for staff members only, please do not share this page.</p>",
                '<meta name="robots" content="noindex">',
            ),
        ),
        "/app": (
            "text/html",
            b'<html><head><title>App</title></head><body><div id="root"></div>'
            b'<script src="/a.js"></script></body></html>',
        ),
        "/private/staff": ("text/html", page("Staff", "<p>Secret staff page with payroll information inside.</p>")),
        "/price-list.pdf": ("application/pdf", PDF),
    }


class Website:
    def __init__(self):
        self.requests: list[tuple[str, str]] = []  # (path, user agent)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.requests.append((self.path, self.headers.get("User-Agent", "")))
                path = self.path.split("#")[0]
                if path in ("/old-page", "/about-us"):
                    self.send_response(301)
                    self.send_header("Location", "/services" if path == "/old-page" else "/about")
                    self.end_headers()
                    return
                item = outer.pages.get(path.rstrip("/") or "/") or outer.pages.get(path)
                if not item:
                    self.send_response(404)
                    self.end_headers()
                    return
                ctype, body = item
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.pages = site(self.base)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def paths(self) -> list[str]:
        return [p for p, _ in self.requests]


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(config, "SITE_IMPORT_ALLOW_PRIVATE", True)
    monkeypatch.setattr(config, "SITE_IMPORT_DELAY_SECONDS", 0)
    monkeypatch.setattr(site_import, "INLINE", True)
    site_import.imports_per_org.clear()
    w = Website()
    yield w
    w.server.shutdown()


def _import(client, h, url, max_pages=25):
    r = client.post("/api/documents/import-site", json={"url": url, "max_pages": max_pages}, headers=h)
    assert r.status_code == 202, r.text
    return client.get(f"/api/documents/imports/{r.json()['id']}", headers=h).json()


def _docs(org_id):
    with session.SessionLocal() as db:
        return {
            d.source_url: (d.filename, [c.heading for c in d.chunks], " ".join(c.text for c in d.chunks))
            for d in db.query(Document).filter_by(org_id=org_id)
            if d.source_url
        }


def test_imports_the_right_pages_with_clean_text(client, web):
    boss = signup(client, "BrightSmile", "boss@brightsmile.test")
    h, org_id = boss["headers"], boss["org"]["id"]
    job = _import(client, h, web.base)
    assert job["status"] == "done", job
    b = web.base
    docs = _docs(org_id)
    assert set(docs) == {f"{b}/", f"{b}/about", f"{b}/services", f"{b}/contact", f"{b}/faq", f"{b}/price-list.pdf"}
    assert job["pages_added"] == 6 and job["pages_updated"] == 0

    results = {d["url"]: d["result"] for d in job["details"]}
    assert "robots.txt" in results[f"{b}/private/staff"]
    assert "not to be indexed" in results[f"{b}/team-only"]
    assert "JavaScript" in results[f"{b}/app"]
    assert "404" in results[f"{b}/broken"]

    # Never requested: other websites, images, addresses with ?query, the blocked folder.
    asked = web.paths()
    assert "/logo.png" not in asked and not any("calendar" in p for p in asked) and "/private/staff" not in asked
    assert asked.count("/services") <= 2 and asked.count("/sitemap.xml") == 1
    assert results[f"{b}/old-page"] == f"skipped: same page as {b}/services"  # a redirect to an imported page
    assert all(ua.startswith("AskOwlBot/") for _, ua in web.requests)

    # Clean text: no menus, footers, scripts or styles; headings become sections.
    name, headings, text = docs[f"{b}/services"]
    assert name == f"127.0.0.1:{web.server.server_address[1]}/services"
    assert "Services and prices > Cleaning" in headings and "Services and prices > Whitening" in headings
    assert "$120" in text and "Safe for sensitive teeth" in text
    for junk in ("All rights reserved", "About us Services", "do not import me", "color:red"):
        assert all(junk not in t for _, _, t in docs.values()), junk
    assert "Dairy" in docs[f"{b}/price-list.pdf"][2] or len(docs[f"{b}/price-list.pdf"][2]) > 500

    # The assistant now answers from the imported pages.
    with session.SessionLocal() as db:
        org = db.get(Organization, org_id)
        a = rag.answer(db, org, "How much does teeth whitening cost?")
        assert not a.handoff and "$299" in a.answer
        a = rag.answer(db, org, "Do you see children?")
        assert not a.handoff and "age two" in a.answer

    listed = client.get("/api/documents", headers=h).json()
    assert sum(1 for d in listed if d["source_url"]) == 6


def test_running_again_updates_instead_of_copying(client, web):
    boss = signup(client, "BrightSmile Two", "boss@brightsmile2.test")
    h, org_id = boss["headers"], boss["org"]["id"]
    _import(client, h, web.base)
    web.pages = site(web.base, services_price="$349")  # the business changed a price on its site
    job = _import(client, h, web.base)
    assert job["status"] == "done" and job["pages_added"] == 0 and job["pages_updated"] == 6
    results = {d["url"]: d["result"] for d in job["details"]}
    assert results[f"{web.base}/services"] == "updated" and results[f"{web.base}/about"] == "unchanged"
    docs = _docs(org_id)
    assert (
        len(docs) == 6 and "$349" in docs[f"{web.base}/services"][2] and "$299" not in docs[f"{web.base}/services"][2]
    )
    with session.SessionLocal() as db:
        assert db.query(Document).filter_by(org_id=org_id).count() == 6  # no copies


def test_page_limit_and_start_page_redirect(client, web):
    boss = signup(client, "BrightSmile Three", "boss@brightsmile3.test")
    job = _import(client, boss["headers"], web.base + "/about-us", max_pages=2)  # redirects to /about
    assert job["status"] == "done" and job["pages_added"] == 2
    assert "limit of 2 pages" in job["error"]
    assert job["details"][0]["url"] == f"{web.base}/about"


def test_rules_roles_and_other_businesses(client, web, monkeypatch):
    boss = signup(client, "BrightSmile Four", "boss@brightsmile4.test")
    h, org_id = boss["headers"], boss["org"]["id"]
    agent, _ = _join(client, h, "agent@brightsmile4.test", "agent")
    assert (
        client.post("/api/documents/import-site", json={"url": web.base}, headers=agent["headers"]).status_code == 403
    )
    assert client.get("/api/documents/imports", headers=agent["headers"]).status_code == 200

    # One import at a time (a recent "running" one blocks; an old one was cut off by a restart and expires).
    with session.SessionLocal() as db:
        db.add(SiteImport(org_id=org_id, url=web.base, status="running"))
        db.commit()
    busy = client.post("/api/documents/import-site", json={"url": web.base}, headers=h)
    assert busy.status_code == 400 and "already running" in busy.json()["detail"]
    with session.SessionLocal() as db:
        job = db.query(SiteImport).filter_by(org_id=org_id).one()
        job.created_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()
    ok = _import(client, h, web.base, max_pages=1)
    assert ok["status"] == "done"
    jobs = client.get("/api/documents/imports", headers=h).json()
    assert jobs[1]["status"] == "failed" and "restarted" in jobs[1]["error"]

    other = signup(client, "Other Clinic", "boss@otherclinic.test")["headers"]
    assert client.get(f"/api/documents/imports/{ok['id']}", headers=other).status_code == 404

    monkeypatch.setattr(config, "SITE_IMPORT_ALLOW_PRIVATE", False)
    for url, msg in (
        ("http://127.0.0.1:8000", "private"),
        ("https://10.1.2.3", "private"),
        ("https://no-such-host.invalid", "could not be found"),
    ):
        r = client.post("/api/documents/import-site", json={"url": url}, headers=h)
        assert r.status_code == 400 and msg in r.json()["detail"], (url, r.text)


def test_unreachable_site_fails_with_a_clear_message(client, web):
    h = signup(client, "BrightSmile Five", "boss@brightsmile5.test")["headers"]
    web.pages = {}
    job = _import(client, h, web.base)
    assert job["status"] == "failed" and "404" in job["error"]


def test_html_reader():
    html = b"""<html><head><title>Menu</title><meta name="description" content="Fresh pasta daily."></head><body>
    <nav><ul><li>Home<li>Menu<li>Contact</ul></nav>
    <div class="hero" aria-hidden="true">Decorative banner text</div>
    <h1>Our menu</h1><h2>Pasta</h2><p>Spaghetti carbonara &amp; salad: $18.</p>
    <p>Spaghetti carbonara &amp; salad: $18.</p>
    <h2>Desserts</h2><p>Tiramisu made in house every morning: $9.</p><div hidden>Old prices</div></body></html>"""
    r = site_import.read_html("https://x.test/menu", html)
    assert r["title"] == "Menu" and r["text"].startswith("# Menu\n\nFresh pasta daily.")
    assert "## Pasta" in r["text"] and "## Desserts" in r["text"] and "## Our menu" in r["text"]
    assert r["text"].count("carbonara & salad") == 1  # repeated line kept once
    for junk in ("Home", "Decorative", "Old prices"):
        assert junk not in r["text"]
    assert site_import.normalize("Example.com/About/#team") == "https://example.com/About"
    assert (
        site_import.site_of("https://www.example.com/x") == site_import.site_of("http://example.com") == "example.com"
    )
