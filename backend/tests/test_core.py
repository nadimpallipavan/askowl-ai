"""End-to-end tests through the real API."""

from conftest import signup

from app.core import config


def test_health(client):
    assert client.get("/health").json()["ok"]


def test_login_required(client):
    assert client.get("/api/documents").status_code == 401
    assert client.post("/api/ask", json={"question": "hi"}).status_code == 401


def test_wrong_password(client):
    r = client.post("/api/auth/login", json={"email": "demo@askowl.ai", "password": "nope"})
    assert r.status_code == 401


def test_duplicate_signup(client):
    signup(client, "Dup Co", "dup@example.com")
    r = client.post(
        "/api/auth/signup",
        json={"business_name": "Dup 2", "email": "dup@example.com", "password": "correct-horse-1"},
    )
    assert r.status_code == 409


def test_demo_answers_and_handoffs(client, demo):
    h = demo["headers"]
    r = client.post("/api/ask", json={"question": "What channel is ESPN on?"}, headers=h).json()
    assert not r["handoff"] and "206" in r["answer"] and r["ticket_id"] > 0
    assert client.post("/api/ask", json={"question": "What's the weather tomorrow?"}, headers=h).json()["handoff"]
    assert client.post("/api/ask", json={"question": "Can you book me a flight?"}, headers=h).json()["handoff"]
    assert client.post("/api/ask", json={"question": "I want a real person"}, headers=h).json()["handoff"]


def test_new_business_uploads_docs_and_is_isolated(client, demo):
    dental = signup(client, "Sunny Dental", "owner@sunnydental.com")
    h = dental["headers"]

    # Empty knowledge base -> hand off, and the demo business's documents are invisible.
    r = client.post("/api/ask", json={"question": "What channel is ESPN on?"}, headers=h).json()
    assert r["handoff"]

    doc = (
        "# Sunny Dental FAQ\n\n## Opening hours\nWe are open Monday to Friday from 8 AM to 6 PM.\n\n"
        "## Cleaning price\nA standard cleaning costs $99 without insurance.\n"
    )
    up = client.post("/api/documents", files=[("files", ("faq.md", doc.encode(), "text/markdown"))], headers=h)
    assert up.status_code == 201, up.text
    assert up.json()["added"][0]["chunk_count"] == 2

    r = client.post("/api/ask", json={"question": "How much is a cleaning?"}, headers=h).json()
    assert not r["handoff"] and "$99" in r["answer"]

    # Demo business can't see or delete the dental document.
    doc_id = up.json()["added"][0]["id"]
    assert client.delete(f"/api/documents/{doc_id}", headers=demo["headers"]).status_code == 404
    names = [d["filename"] for d in client.get("/api/documents", headers=demo["headers"]).json()]
    assert "faq.md" not in names

    # Deleting removes the knowledge.
    assert client.delete(f"/api/documents/{doc_id}", headers=h).status_code == 204
    assert client.post("/api/ask", json={"question": "How much is a cleaning?"}, headers=h).json()["handoff"]


def test_unsupported_upload(client):
    acme = signup(client, "Acme", "a@acme.com")
    r = client.post(
        "/api/documents",
        files=[("files", ("x.exe", b"MZ", "application/octet-stream"))],
        headers=acme["headers"],
    )
    assert r.status_code == 400


def test_public_widget(client, demo):
    slug = demo["org"]["slug"]
    cfg = client.get(f"/api/public/{slug}/config").json()
    assert "StreamLine" in cfg["name"]
    r = client.post(f"/api/public/{slug}/ask", json={"question": "My remote won't pair"}).json()
    assert not r["handoff"] and "batteries" in r["answer"].lower()
    assert client.get("/api/public/no-such-business/config").status_code == 404
    web = client.get("/api/tickets", headers=demo["headers"]).json()
    assert any(t["channel"] == "web" for t in web)


def test_voice_line_per_business(client, demo):
    slug = demo["org"]["slug"]
    xml = client.post(f"/voice/{slug}/incoming", data={"From": "+15550002000"}).text
    assert "<Gather" in xml and f"/voice/{slug}/respond" in xml
    xml = client.post(
        f"/voice/{slug}/respond", data={"SpeechResult": "my tv says no signal", "From": "+15550001111"}
    ).text
    assert "HDMI" in xml
    xml = client.post(f"/voice/{slug}/respond", data={"SpeechResult": "I want to speak to an agent"}).text
    assert "ticket number" in xml
    assert "not set up" in client.post("/voice/unknown-biz/incoming").text


def test_staff_closes_handoff_ticket(client, demo):
    h = demo["headers"]
    tid = client.post("/api/ask", json={"question": "I want a real person"}, headers=h).json()["ticket_id"]
    r = client.patch(f"/api/tickets/{tid}", json={"status": "closed", "note": "Called back"}, headers=h)
    assert r.json()["status"] == "closed"
    other = signup(client, "Other", "o@other.com")
    assert client.patch(f"/api/tickets/{tid}", json={"status": "closed"}, headers=other["headers"]).status_code == 404


def test_settings(client, demo):
    h = demo["headers"]
    s = client.patch(
        "/api/settings",
        json={"greeting": "Hello from StreamLine!", "handoff_number": "+15615550123"},
        headers=h,
    ).json()
    assert s["greeting"] == "Hello from StreamLine!" and s["voice_webhook_url"].endswith("/incoming")
    assert client.patch("/api/settings", json={"handoff_number": "call me"}, headers=h).status_code == 422
    client.patch("/api/settings", json={"greeting": "", "handoff_number": ""}, headers=h)


def test_eval_cases_and_run(client, demo):
    h = demo["headers"]
    assert len(client.get("/api/eval/cases", headers=h).json()) >= 20
    report = client.post("/api/eval/run", headers=h).json()
    assert report["total"] >= 20 and report["accuracy"] >= 0.9
    assert client.get("/api/stats", headers=h).json()["eval"]["accuracy"] == report["accuracy"]


def test_invoice_audit_per_business(client):
    shop = signup(client, "Invoice Co", "owner@invoiceco.com")
    h = shop["headers"]
    sample = (config.TENANTS_DIR / "demo_streaming" / "invoices" / "sample_cdn_invoice.txt").read_text()

    # No contracts yet -> clear message
    r = client.post("/api/invoice/check", json={"text": sample}, headers=h)
    assert r.status_code == 400 and "contract" in r.json()["detail"].lower()

    contract = client.post("/api/contracts/sample", headers=h).json()
    client.post(
        "/api/contracts",
        json={"vendor": "Other Telecom Ltd", "rates": {"SIP trunk": 25.0}},
        headers=h,
    )
    # Vendor picked automatically from the invoice text
    r = client.post("/api/invoice/check", json={"text": sample}, headers=h).json()
    assert r["contract_vendor"] == "EdgeFast CDN Inc." and r["potential_savings"] == 2789.0

    # Real PDF invoice with a table, slightly different item names, 4 planted problems
    pdf = config.REPO_DIR / "docs" / "samples" / "Sample vendor invoice - EdgeFast.pdf"
    up = client.post("/api/invoice/upload", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")}, headers=h)
    assert up.status_code == 200, up.text
    res = up.json()
    kinds = sorted(f["type"] for f in res["flags"])
    assert kinds == ["math_error", "not_in_contract", "quantity_over_usage", "rate_overcharge"]
    assert res["potential_savings"] == 1395.0 and res["line_count"] == 6

    # Plain-text invoice with space-separated columns
    columns = (
        "EdgeFast CDN Inc.\nInvoice No: EF-9\n\nDescription            Qty      Rate     Amount\n"
        "Origin Shield          1        250.00   250.00\nTOTAL                                     250.00\n"
    )
    r = client.post("/api/invoice/check", json={"text": columns, "contract_id": contract["id"]}, headers=h).json()
    assert r["status"] == "approved" and r["line_count"] == 1

    # History, status tracking, totals
    hist = client.get("/api/invoice/audits", headers=h).json()
    assert len(hist["audits"]) == 3 and hist["total_found"] == 2789.0 + 1395.0
    client.patch(f"/api/invoice/audits/{res['audit_id']}", json={"status": "resolved"}, headers=h)
    assert client.get("/api/invoice/audits", headers=h).json()["total_recovered"] == 1395.0

    # Another business can't see or use these contracts and audits
    other = signup(client, "Other Invoice", "o@otherinvoice.com")
    oh = other["headers"]
    assert client.get("/api/contracts", headers=oh).json() == []
    assert client.get(f"/api/invoice/audits/{res['audit_id']}", headers=oh).status_code == 404
    r = client.post("/api/invoice/check", json={"text": sample, "contract_id": contract["id"]}, headers=oh)
    assert r.status_code == 400  # no contracts of its own
    assert client.delete(f"/api/contracts/{contract['id']}", headers=oh).status_code == 404


def test_unknown_vendor_asks_to_pick_contract(client):
    shop = signup(client, "Unknown Vendor Co", "owner@unknownvendor.com")
    h = shop["headers"]
    client.post("/api/contracts/sample", headers=h)
    text = "Vendor: Totally Different Corp\nWidget | 2 | 10.00 | 20.00\nTOTAL | | | 20.00"
    r = client.post("/api/invoice/check", json={"text": text}, headers=h)
    assert r.status_code == 400 and "which vendor" in r.json()["detail"]


def test_empty_secret_key_env_uses_default(monkeypatch):
    import importlib

    from app.core import config as cfg

    monkeypatch.setenv("SECRET_KEY", "")
    reloaded = importlib.reload(cfg)
    assert reloaded.SECRET_KEY.startswith("dev-only")
    monkeypatch.delenv("SECRET_KEY")
    importlib.reload(cfg)


def test_pdf_headings_become_sections(client):
    """PDF section titles (bigger/bold font) must split the document into separate sections."""
    pdf = config.REPO_DIR / "docs" / "samples" / "FreshCart Wholesale FAQ - sample.pdf"
    shop = signup(client, "FreshCart sample", "owner@freshcart-sample.in")
    h = shop["headers"]
    files = [("files", (pdf.name, pdf.read_bytes(), "application/pdf"))]
    up = client.post("/api/documents", files=files, headers=h)
    assert up.status_code == 201, up.text
    assert up.json()["added"][0]["chunk_count"] >= 14
    for question, expected in [
        ("What is the minimum order amount?", "5,000"),
        ("How long does account approval take?", "1 business day"),
        ("What is your helpline number?", "90000 22222"),
    ]:
        r = client.post("/api/ask", json={"question": question}, headers=h).json()
        assert not r["handoff"] and expected in r["answer"], (question, r)
    off_topic = {"question": "Can you book me a train ticket?"}
    assert client.post("/api/ask", json=off_topic, headers=h).json()["handoff"]


def test_insights_and_quick_answer_close_the_gap(client):
    shop = signup(client, "Gap Shop", "owner@gapshop.com")
    h = shop["headers"]
    doc = "# Gap Shop FAQ\n\n## Opening hours\nWe are open every day from 9 AM to 9 PM.\n"
    client.post("/api/documents", files=[("files", ("faq.md", doc.encode(), "text/markdown"))], headers=h)

    # Customers ask something the documents don't cover (twice, different wording) + one answered question
    for q in ["Do you deliver to Riverside?", "do you deliver to riverside", "When are you open?"]:
        client.post("/api/public/gap-shop/ask", json={"question": q})
    client.post("/api/ask", json={"question": "I want a real person"}, headers=h)  # not a knowledge gap

    data = client.get("/api/analytics?days=7", headers=h).json()
    assert data["total"] == 4 and data["ai_resolved"] == 1
    assert data["channels"] == {"web": 3, "playground": 1}
    assert len(data["series"]) == 7 and sum(d["ai_resolved"] for d in data["series"]) == 1
    gaps = data["knowledge_gaps"]
    assert len(gaps) == 1 and gaps[0]["count"] == 2 and gaps[0]["open"] == 2
    assert data["top_sections"][0]["section"].endswith("Opening hours")

    # Owner answers the gap once -> AI answers it from now on, open tickets get closed
    r = client.post(
        "/api/documents/quick-answer",
        json={
            "question": gaps[0]["question"],
            "answer": "Yes, we deliver to Riverside every Tuesday and Friday.",
        },
        headers=h,
    )
    assert r.status_code == 201 and r.json()["tickets_closed"] == 2
    a = client.post("/api/public/gap-shop/ask", json={"question": "Do you deliver to Riverside?"}).json()
    assert not a["handoff"] and "Tuesday" in a["answer"]
    assert client.get("/api/analytics?days=7", headers=h).json()["knowledge_gaps"][0]["open"] == 0

    # Other businesses can't read this business's insights
    other = signup(client, "Other Gap", "o@othergap.com")
    assert client.get("/api/analytics", headers=other["headers"]).json()["total"] == 0


def test_stale_gap_is_flagged_when_documents_now_answer_it(client):
    shop = signup(client, "Stale Shop", "owner@staleshop.com")
    h = shop["headers"]
    client.post("/api/ask", json={"question": "What is the minimum order amount?"}, headers=h)  # empty KB
    gap = client.get("/api/analytics", headers=h).json()["knowledge_gaps"][0]
    assert gap["open"] == 1 and gap["answerable_now"] is False

    doc = "# Stale Shop FAQ\n\n## Minimum order\nThe minimum order amount is Rs. 5,000.\n"
    client.post("/api/documents", files=[("files", ("faq.md", doc.encode(), "text/markdown"))], headers=h)
    gap = client.get("/api/analytics", headers=h).json()["knowledge_gaps"][0]
    assert gap["answerable_now"] is True

    r = client.post("/api/tickets/close-question", json={"question": gap["question"]}, headers=h).json()
    assert r["tickets_closed"] == 1
    gap = client.get("/api/analytics", headers=h).json()["knowledge_gaps"][0]
    assert gap["open"] == 0 and gap["answerable_now"] is False
    other = signup(client, "Stale Other", "o@staleother.com")
    r = client.post("/api/tickets/close-question", json={"question": gap["question"]}, headers=other["headers"])
    assert r.json()["tickets_closed"] == 0


def test_research_blocks_unsafe_links():
    from app.services import research

    for bad in [
        "http://localhost:8000/x",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://169.254.169.254/latest",
        "file:///etc/passwd",
        "ftp://example.com/x",
    ]:
        s = research.fetch(bad)
        assert s.error and not s.text, bad


def test_research_from_links_and_save_to_knowledge_base(client, monkeypatch):
    from app.services import research

    pages = {
        "https://cdn-prices.example/compare": research.Source(
            url="https://cdn-prices.example/compare",
            title="CDN pricing compared",
            text="Our survey compared five CDN providers. BunnyFast charges $0.01 per GB of bandwidth in North "
            "America. EdgeFast charges $0.03 per GB of bandwidth for the same region. Support plans vary widely "
            "between providers. The weather was nice during the survey.",
        ),
        "https://broken.example": research.Source(url="https://broken.example", error="Could not load this page."),
    }
    monkeypatch.setattr(research, "fetch", lambda u: pages[u])
    shop = signup(client, "Research Co", "owner@researchco.com")
    h = shop["headers"]

    # No links and no AI key -> clear explanation
    r = client.post("/api/research", json={"question": "Which CDN is cheapest per GB?"}, headers=h)
    assert r.status_code == 400 and "link" in r.json()["detail"].lower()

    r = client.post(
        "/api/research",
        json={"question": "Which CDN charges the lowest price per GB of bandwidth?", "urls": list(pages)},
        headers=h,
    )
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["mode"] == "links-offline"
    assert "$0.01 per GB" in rep["markdown"] and "[1]" in rep["markdown"]
    assert "weather" not in rep["markdown"]  # irrelevant sentence left out
    assert rep["sources"][1]["error"]  # broken link reported, not fatal

    # Save to the knowledge base -> the assistant can answer from it
    saved = client.post(f"/api/research/{rep['id']}/save", headers=h)
    assert saved.status_code == 200
    assert client.post(f"/api/research/{rep['id']}/save", headers=h).status_code == 409
    a = client.post("/api/ask", json={"question": "What does BunnyFast charge per GB?"}, headers=h).json()
    assert not a["handoff"] and "$0.01" in a["answer"]

    # Another business can't see it
    other = signup(client, "Research Other", "o@researchother.com")
    assert client.get(f"/api/research/{rep['id']}", headers=other["headers"]).status_code == 404
    assert client.get("/api/research", headers=other["headers"]).json() == []


def test_research_parses_claude_web_search_response():
    """Shape from the Anthropic web search tool docs: text blocks with web_search_result_location citations."""
    from app.services import research

    content = [
        {"type": "text", "text": "I'll research this.\n"},
        {
            "type": "server_tool_use",
            "id": "srvtoolu_1",
            "name": "web_search",
            "input": {"query": "cdn prices"},
        },
        {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": []},
        {
            "type": "text",
            "text": "\n# CDN prices\n\nBunnyFast is cheapest",
            "citations": [
                {
                    "type": "web_search_result_location",
                    "url": "https://a.example",
                    "title": "A",
                    "cited_text": "x",
                }
            ],
        },
        {
            "type": "text",
            "text": " and EdgeFast costs more.",
            "citations": [
                {
                    "type": "web_search_result_location",
                    "url": "https://b.example",
                    "title": "B",
                    "cited_text": "y",
                },
                {
                    "type": "web_search_result_location",
                    "url": "https://a.example",
                    "title": "A",
                    "cited_text": "z",
                },
            ],
        },
    ]
    md, sources = research.parse_web_response(content)
    assert md.startswith("# CDN prices") and "I'll research" not in md
    assert "cheapest [1]" in md and "more. [2][1]" in md
    assert [s["url"] for s in sources] == ["https://a.example", "https://b.example"]


def test_frontend_files_are_always_rechecked(client):
    """Browsers must not keep an old widget or app after an update."""
    for path in ("/", "/app/", "/widget/widget.js", "/assets/js/app.js", "/assets/js/landing.js"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", path
        again = client.get(path, headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304, path  # unchanged: nothing is downloaded again


def test_homepage_and_dashboard_addresses(client, monkeypatch):
    from app.core import config

    home = client.get("/").text
    assert "The front desk that answers every call." in home and 'href="/app/#signup"' in home
    app_page = client.get("/app/").text
    assert 'id="authForm"' in app_page and "/assets/js/app.js" in app_page
    assert client.get("/app", follow_redirects=True).status_code == 200
    monkeypatch.setattr(config, "DEMO_BUSINESS", "streamline-tv-internet-demo")
    monkeypatch.setattr(config, "CONTACT_EMAIL", "hello@askowl.test")
    info = client.get("/api/info").json()
    assert info["demo_business"] == "streamline-tv-internet-demo" and info["contact_email"] == "hello@askowl.test"
    assert config.app_url("tickets").endswith("/app/#tickets")


def test_privacy_and_terms_pages(client):
    for path, heading in (("/privacy/", "Privacy policy"), ("/terms/", "Terms of service")):
        r = client.get(path)
        assert r.status_code == 200 and f"<h1>{heading}</h1>" in r.text
    assert client.get("/privacy", follow_redirects=True).status_code == 200
    home = client.get("/").text
    assert 'href="/privacy/"' in home and 'href="/terms/"' in home


def test_api_docs_are_off_in_production(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(main.config, "APP_ENV", "production")
    monkeypatch.setattr(main.config, "SECRET_KEY", "test-production-secret-0123456789")
    with TestClient(main.create_app()) as prod:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert prod.get(path).status_code == 404, path
    monkeypatch.setattr(main.config, "APP_ENV", "development")
    with TestClient(main.create_app()) as dev:
        assert dev.get("/docs").status_code == 200


def test_version_in_info(client):
    from app.version import VERSION

    assert client.get("/api/info").json()["version"] == VERSION
