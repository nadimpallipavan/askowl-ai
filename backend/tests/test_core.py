from fastapi.testclient import TestClient

from app.core import config
from app.main import app
from app.services import evals, invoice, rag

client = TestClient(app)


def test_answers_from_knowledge_base():
    a = rag.get_kb("demo_streaming").answer("What channel is ESPN on?")
    assert not a.handoff and "206" in a.answer


def test_hands_off_off_topic_and_human_requests():
    kb = rag.get_kb("demo_streaming")
    assert kb.answer("What's the weather tomorrow?").handoff
    assert kb.answer("Let me talk to a real person").handoff
    assert kb.answer("Can you book me a flight?").handoff


def test_other_business_tenant_works():
    a = rag.get_kb("demo_dental").answer("How much is a cleaning?")
    assert not a.handoff and "$99" in a.answer


def test_invoice_flags_overcharges():
    text = (config.tenant_dir("demo_streaming") / "invoices" / "sample_cdn_invoice.txt").read_text()
    r = invoice.audit(text)
    kinds = {f["type"] for f in r["flags"]}
    assert {"rate_overcharge", "duplicate", "math_error", "not_in_contract", "quantity_over_usage"} <= kinds
    assert r["potential_savings"] == 2789.0


def test_clean_invoice_is_approved():
    text = (
        "Vendor: EdgeFast CDN Inc.\nInvoice #: OK-1\n"
        "Origin Shield (monthly) | 1 | 250.00 | 250.00\nTOTAL | | | 250.00"
    )
    assert invoice.audit(text)["status"] == "approved"


def test_eval_runs():
    r = evals.run("demo_streaming")
    assert r["total"] >= 20 and r["accuracy"] >= 0.9


def test_api_and_voice_endpoints():
    assert client.get("/health").json()["ok"]
    r = client.post("/api/ask", json={"question": "My remote won't pair"}).json()
    assert r["ticket_id"] > 0 and not r["handoff"]
    xml = client.post("/voice/incoming").text
    assert "<Gather" in xml
    xml = client.post(
        "/voice/respond", data={"SpeechResult": "my tv says no signal", "From": "+15550001111"}
    ).text
    assert "HDMI" in xml and "<Gather" in xml
    xml = client.post("/voice/respond", data={"SpeechResult": "I want to speak to an agent"}).text
    assert "ticket number" in xml
