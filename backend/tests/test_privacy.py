"""Private details never reach the knowledge base, the AI, or the chat history."""

import io
import uuid

from app.services import privacy

SHEET = """# Staff notes
Front desk wifi password: Harbor2024!
Stripe key sk_live_51Habcdefghijklmnop
Card on file 4242 4242 4242 4242 for supplies.
Owner SSN 123-45-6789.
Bank account number: 000123456789
Day pass - $20 per visit. Call 555-123-4567. Order 10023 ships Friday.
"""


def test_private_details_are_removed():
    text, found = privacy.scrub(SHEET)
    for secret in ("Harbor2024!", "sk_live_51Habcdefghijklmnop", "4242 4242 4242 4242", "123-45-6789", "000123456789"):
        assert secret not in text
    assert found == {"secret": 1, "password": 1, "bank": 1, "card": 1, "ssn": 1}
    # Ordinary business facts stay
    for keep in ("Day pass - $20 per visit", "555-123-4567", "Order 10023 ships Friday"):
        assert keep in text
    assert privacy.summary({"card": 2, "password": 1}) == "2 card numbers and 1 password"


def test_customer_message_drops_card_numbers_but_not_order_numbers():
    text, removed = privacy.scrub_message("my card is 4111-1111-1111-1111 and order 1234567890123")
    assert removed and "4111" not in text and "1234567890123" in text
    assert privacy.scrub_message("Where is order A-1234?") == ("Where is order A-1234?", False)


def _signup(client):
    email = f"owner-{uuid.uuid4().hex[:8]}@privacytest.com"
    body = {"email": email, "password": "Privacy-pass-9", "business_name": "Privacy Spa"}
    r = client.post("/api/auth/signup", json=body)
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_upload_reports_what_was_removed(client):
    s = _signup(client)
    h = {"Authorization": f"Bearer {s['token']}"}
    upload = {"files": ("notes.md", io.BytesIO(SHEET.encode()), "text/markdown")}
    r = client.post("/api/documents", headers=h, files=upload)
    assert r.status_code == 201, r.text
    doc = r.json()["added"][0]
    assert "card number" in doc["removed"] and "password" in doc["removed"]
    listed = client.get("/api/documents", headers=h).json()
    assert listed[0]["removed"] == doc["removed"]


def test_card_number_in_chat_is_never_stored(client):
    s = _signup(client)
    slug = s["org"]["slug"]
    r = client.post(f"/api/public/{slug}/ask", json={"question": "can I pay with 4242424242424242?"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["private_removed"] and "removed the card" in out["answer"]
    h = {"Authorization": f"Bearer {s['token']}"}
    chat = client.get(f"/api/chats/{out['chat_id']}", headers=h)
    assert "4242424242424242" not in chat.text
