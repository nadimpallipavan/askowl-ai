"""Phone line: both carriers, the minutes counter and the cost limits."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, inspect, text

from app.db import session
from app.db.models import VoiceCall
from tests.conftest import signup


def _call(client, slug, sid, said="what are your opening hours", caller="+15550002222"):
    client.post(f"/voice/{slug}/incoming", data={"CallSid": sid, "From": caller})
    return client.post(f"/voice/{slug}/respond", data={"CallSid": sid, "From": caller, "SpeechResult": said}).text


def test_telnyx_line_and_minutes_counter(client):
    biz = signup(client, "Phone Shop", "owner@phoneshop.com")
    h, slug = biz["headers"], biz["org"]["slug"]

    s = client.patch("/api/settings", json={"voice_provider": "telnyx"}, headers=h).json()
    assert s["voice_provider"] == "telnyx" and s["voice_status_url"].endswith(f"/voice/{slug}/status")
    xml = client.post(f"/voice/{slug}/incoming", data={"CallSid": "v3:abc", "From": "+15550001111"}).text
    assert 'transcriptionEngine="Deepgram"' in xml and f"/voice/{slug}/respond" in xml

    # Telnyx can post JSON; a 95-second call counts as 2 minutes (carriers round up).
    r = client.post(
        f"/voice/{slug}/status", json={"CallSid": "v3:abc", "CallStatus": "completed", "CallDuration": "95"}
    )
    assert r.status_code == 204
    u = client.get("/api/voice/usage", headers=h).json()
    assert u["month_calls"] == 1 and u["month_minutes"] == 2 and u["calls"][0]["seconds"] == 95
    assert u["month_cost"] == round(2 * u["cost_per_minute"], 2)

    # Repeated webhooks don't create duplicate calls; another business can't see these calls.
    client.post(f"/voice/{slug}/incoming", data={"CallSid": "v3:abc", "From": "+15550002000"})
    assert client.get("/api/voice/usage", headers=h).json()["month_calls"] == 1
    other = signup(client, "Not Phone Shop", "owner@notphone.com")
    assert client.get("/api/voice/usage", headers=other["headers"]).json()["month_calls"] == 0


def test_monthly_limit_and_call_length_limit(client):
    biz = signup(client, "Busy Line", "owner@busyline.com")
    h, slug = biz["headers"], biz["org"]["slug"]
    client.patch("/api/settings", json={"voice_minutes_limit": 3, "handoff_number": "+15615550199"}, headers=h)

    _call(client, slug, "CA1")
    client.post(f"/voice/{slug}/status", data={"CallSid": "CA1", "CallStatus": "completed", "CallDuration": "180"})
    xml = client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA2", "From": "+15550002000"}).text
    assert "not available" in xml and "<Dial>+15615550199</Dial>" in xml  # over the limit: send to staff
    u = client.get("/api/voice/usage", headers=h).json()
    assert u["month_blocked"] == 1 and u["minutes_left"] == 0

    # Raising the limit lets calls through again; a call past its time limit is wrapped up.
    client.patch("/api/settings", json={"voice_minutes_limit": 0, "voice_max_call_minutes": 5}, headers=h)
    assert "<Gather" in client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA3", "From": "+15550002000"}).text
    db = session.SessionLocal()
    call = db.query(VoiceCall).filter_by(call_id="CA3").one()
    call.started_at = datetime.now(UTC) - timedelta(minutes=6)
    db.commit()
    db.close()
    xml = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA3", "SpeechResult": "hello"}).text
    assert "time limit" in xml and "<Dial>" in xml

    assert client.patch("/api/settings", json={"voice_provider": "skype"}, headers=h).status_code == 422
    assert client.patch("/api/settings", json={"voice_minutes_limit": -1}, headers=h).status_code == 422


def test_old_database_gets_new_columns(tmp_path):
    """A database made before v0.8 is upgraded in place, keeping its rows."""
    url = f"sqlite:///{tmp_path / 'old.db'}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE organizations (id INTEGER PRIMARY KEY, name VARCHAR(200), slug VARCHAR(80))"))
        conn.execute(text("INSERT INTO organizations (name, slug) VALUES ('Old Biz', 'old-biz')"))
    with engine.begin() as conn:
        session._add_missing_columns(conn)  # noqa: SLF001
        session._add_missing_columns(conn)  # noqa: SLF001  (safe to run twice)
    cols = {c["name"] for c in inspect(engine).get_columns("organizations")}
    assert {"voice_provider", "voice_minutes_limit", "voice_max_call_minutes"} <= cols
    with engine.connect() as conn:
        row = conn.execute(text("SELECT name, voice_provider, voice_max_call_minutes FROM organizations")).one()
    assert tuple(row) == ("Old Biz", "twilio", 10)


def test_existing_logins_become_owners(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE organizations (id INTEGER PRIMARY KEY, name VARCHAR(200))"))
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, org_id INTEGER, email VARCHAR(254))"))
        conn.execute(text("INSERT INTO users (org_id, email) VALUES (1, 'first@biz.com')"))
        session._add_missing_columns(conn)  # noqa: SLF001
    with engine.connect() as conn:
        assert conn.execute(text("SELECT role FROM users")).scalar_one() == "owner"
