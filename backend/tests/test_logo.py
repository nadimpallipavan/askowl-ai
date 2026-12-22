"""The chat look (logo, "Powered by AskOwl AI") and honest booking replies."""

import base64

from tests.conftest import set_plan, signup

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_logo_upload_shows_in_chat_and_powered_by_always(client):
    boss = signup(client, "Logo Bakery", "boss@logobakery.com")
    slug, h = boss["org"]["slug"], boss["headers"]

    cfg = client.get(f"/api/public/{slug}/config").json()
    assert cfg["logo"] == "" and cfg["name"] == "Logo Bakery" and cfg["branding"] is True

    r = client.post("/api/settings/logo", headers=h, files={"file": ("logo.png", PNG, "image/png")})
    assert r.status_code == 200, r.text
    url = r.json()["widget_logo_url"]
    assert f"/api/public/{slug}/logo?v=1" in url

    cfg = client.get(f"/api/public/{slug}/config").json()
    assert cfg["logo"] == url
    img = client.get(f"/api/public/{slug}/logo?v=1")
    assert img.status_code == 200 and img.content == PNG
    assert img.headers["content-type"] == "image/png" and img.headers["x-content-type-options"] == "nosniff"

    # Every plan keeps "Powered by AskOwl AI"
    for plan in ("starter", "growth", "pro"):
        set_plan(slug, plan, subscription_status="active")
        assert client.get(f"/api/public/{slug}/config").json()["branding"] is True

    assert client.delete("/api/settings/logo", headers=h).json()["widget_logo_url"] == ""
    assert client.get(f"/api/public/{slug}/logo").status_code == 404


def test_logo_refuses_svg_big_and_strangers(client):
    boss = signup(client, "Svg Bakery", "boss@svgbakery.com")
    h = boss["headers"]
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    r = client.post("/api/settings/logo", headers=h, files={"file": ("x.svg", svg, "image/svg+xml")})
    assert r.status_code == 400 and "PNG, JPG or WebP" in r.json()["detail"]
    big = PNG + b"\0" * (300 * 1024)
    r = client.post("/api/settings/logo", headers=h, files={"file": ("big.png", big, "image/png")})
    assert r.status_code == 400 and "300 KB" in r.json()["detail"]
    assert client.post("/api/settings/logo", files={"file": ("logo.png", PNG, "image/png")}).status_code == 401


def test_booking_request_when_booking_is_off_is_honest(client):
    """Asking to book while online booking is off: a plain "not available here" and a handoff, never promised times."""
    boss = signup(client, "No Booking Salon", "boss@nobookingsalon.com")
    slug = boss["org"]["slug"]
    q = {"question": "Can I book an appointment for Saturday?", "visitor_id": "v-nb"}
    r = client.post(f"/api/public/{slug}/ask", json=q)
    a = r.json()
    assert r.status_code == 200 and a["handoff"] is True and "booking" not in a
    assert "isn't available in this chat" in a["answer"] and a.get("contact_key")
