"""Sign in with Google (tokens signed by a test key standing in for Google's) and the live dashboard pulse."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core import config
from app.services import google_auth
from tests.conftest import signup
from tests.test_booking import _at, _day, _setup

CLIENT_ID = "1234-test.apps.googleusercontent.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(email="ana@gmail.com", sub="google-ana", key=KEY, **changes) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": sub,
        "email": email,
        "email_verified": True,
        "name": "Ana Diaz",
        "iat": now,
        "exp": now + 3600,
    } | changes
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test"})


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(google_auth, "_signing_key", lambda t: KEY.public_key())


def test_google_off_by_default(client):
    assert client.get("/api/info").json()["google_client_id"] == ""
    r = client.post("/api/auth/google", json={"credential": token()})
    assert r.status_code == 401 and "isn't set up" in r.json()["detail"]


def test_new_account_with_google(client, google):
    assert client.get("/api/info").json()["google_client_id"] == CLIENT_ID
    first = client.post("/api/auth/google", json={"credential": token()}).json()
    assert first == {"need_business": True, "email": "ana@gmail.com", "name": "Ana Diaz"}

    s = client.post("/api/auth/google", json={"credential": token(), "business_name": "Ana's Salon"}).json()
    assert s["org"]["name"] == "Ana's Salon" and s["user"]["role"] == "owner" and s["user"]["name"] == "Ana Diaz"
    assert s["user"]["google"] is True and s["user"]["has_password"] is False
    h = {"Authorization": f"Bearer {s['token']}"}

    # No password yet: password login can't work, but they can choose one without a "current password".
    assert client.post("/api/auth/login", json={"email": "ana@gmail.com", "password": ""}).status_code in (401, 422)
    r = client.post("/api/auth/password", json={"new_password": "salon-pass-1"}, headers=h)
    assert r.status_code == 200 and r.json()["user"]["has_password"] is True
    assert (
        client.post("/api/auth/login", json={"email": "ana@gmail.com", "password": "salon-pass-1"}).status_code == 200
    )

    # Next time, Google logs straight in (no business name needed), to the same business.
    again = client.post("/api/auth/google", json={"credential": token()}).json()
    assert again["org"]["id"] == s["org"]["id"] and again["user"]["id"] == s["user"]["id"]


def test_google_links_to_an_existing_password_account(client, google):
    s = signup(client, "Bob Plumbing", "Bob@Gmail.com")
    r = client.post("/api/auth/google", json={"credential": token("bob@gmail.com", "google-bob")}).json()
    assert r["user"]["id"] == s["user"]["id"] and r["user"]["google"] is True and r["user"]["has_password"] is True
    # The email is now tied to that Google account; a different Google account with the same email is refused.
    other = client.post("/api/auth/google", json={"credential": token("bob@gmail.com", "google-someone-else")})
    assert other.status_code == 401 and "different Google account" in other.json()["detail"]


@pytest.mark.parametrize(
    "bad",
    [
        {"aud": "someone-elses-client-id"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 3600},
        {"email_verified": False},
        {"email": None},
        {"key": OTHER_KEY},  # not signed by Google
    ],
)
def test_bad_google_tokens_are_refused(client, google, bad):
    t = token(**bad)
    r = client.post("/api/auth/google", json={"credential": t, "business_name": "Hacker Inc"})
    assert r.status_code == 401, r.text
    garbage = client.post("/api/auth/google", json={"credential": "x" * 40})
    assert garbage.status_code == 401


def test_join_a_team_with_google(client, google, mail):
    boss = signup(client, "Google Team Cafe", "boss@googleteamcafe.com")
    h = boss["headers"]
    inv = client.post("/api/team/invites", json={"email": "sam@gmail.com", "role": "agent"}, headers=h).json()
    link = inv["link"]
    tok = link.split("#invite=")[1]
    wrong = client.post(f"/api/invites/{tok}/accept-google", json={"credential": token("other@gmail.com", "g-other")})
    assert wrong.status_code == 400 and "sam@gmail.com" in wrong.json()["detail"]
    ok = client.post(f"/api/invites/{tok}/accept-google", json={"credential": token("sam@gmail.com", "g-sam")})
    assert ok.status_code == 201, ok.text
    s = ok.json()
    assert s["org"]["id"] == boss["org"]["id"] and s["user"]["role"] == "agent" and s["user"]["google"] is True
    # The invite is used up.
    assert (
        client.post(
            f"/api/invites/{tok}/accept-google", json={"credential": token("sam@gmail.com", "g-sam")}
        ).status_code
        == 400
    )
    # And Sam can log in with Google from now on.
    assert (
        client.post("/api/auth/google", json={"credential": token("sam@gmail.com", "g-sam")}).json()["user"]["role"]
        == "agent"
    )


def test_pulse_shows_new_handoffs_and_bookings(client):
    boss, h, slug, sid = _setup(client, "Pulse Dental", "boss@pulsedental.com")
    other = signup(client, "Pulse Other", "boss@pulseother.com")["headers"]
    p0 = client.get("/api/pulse", headers=h).json()
    assert p0["open_handoffs"] == 0 and p0["latest_handoff"] is None and p0["importing"] is False

    client.post("/api/ask", json={"question": "Can I talk to a human?"}, headers=h)  # practice: not counted
    r = client.post(f"/api/public/{slug}/ask", json={"question": "I need to speak to a person please"}).json()
    p1 = client.get("/api/pulse", headers=h).json()
    assert p1["open_handoffs"] == 1 and p1["last_ticket"] > p0["last_ticket"]
    assert p1["latest_handoff"]["id"] == r["ticket_id"] and p1["latest_handoff"]["channel"] == "web"

    client.post(
        f"/api/public/{slug}/tickets/{r['ticket_id']}/contact",
        json={"key": r["contact_key"], "name": "Ana", "contact": "ana@example.com"},
    )
    p2 = client.get("/api/pulse", headers=h).json()
    assert p2["last_event"] > p1["last_event"] and p2["latest_handoff"]["contact_name"] == "Ana"

    appt = client.post(
        f"/api/public/{slug}/appointments",
        json={"service_id": sid, "start": _at(_day(), 10), "name": "Ana Diaz", "contact": "ana@example.com"},
    ).json()
    p3 = client.get("/api/pulse", headers=h).json()
    assert p3["last_appointment"] == appt["id"] and p3["latest_booking"]["customer_name"] == "Ana Diaz"
    client.post(f"/api/appointments/{appt['id']}/cancel", headers=h)
    p4 = client.get("/api/pulse", headers=h).json()
    assert p4["cancelled_appointments"] == p3["cancelled_appointments"] + 1 and p4["latest_booking"] is None

    # Other businesses see nothing of this.
    po = client.get("/api/pulse", headers=other).json()
    assert po["open_handoffs"] == 0 and po["latest_handoff"] is None and po["latest_booking"] is None
    assert client.get("/api/pulse").status_code == 401
