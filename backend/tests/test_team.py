"""Team members: invite links, what each role may do, and the rules that protect owners."""

from datetime import UTC, datetime, timedelta

from app.db import session
from app.db.models import Invite
from tests.conftest import signup


def _join(client, owner_headers, email, role, name="Sam"):
    r = client.post("/api/team/invites", json={"email": email, "role": role}, headers=owner_headers)
    assert r.status_code == 201, r.text
    token = r.json()["link"].split("#invite=")[1]
    r = client.post(f"/api/invites/{token}/accept", json={"name": name, "password": "staff-pass-1"})
    assert r.status_code == 201, r.text
    data = r.json()
    data["headers"] = {"Authorization": f"Bearer {data['token']}"}
    return data, token


def test_invite_link_and_agent_access(client):
    boss = signup(client, "Team Cafe", "boss@teamcafe.com")
    h = boss["headers"]
    assert boss["user"]["role"] == "owner"

    r = client.post("/api/team/invites", json={"email": "Sam@TeamCafe.com", "role": "agent"}, headers=h)
    link = r.json()["link"]
    assert "/app/#invite=" in link and r.json()["email"] == "sam@teamcafe.com"
    token = link.split("#invite=")[1]
    with session.SessionLocal() as db:  # only a fingerprint of the link is stored
        assert db.query(Invite).filter(Invite.token_hash == token).count() == 0
    info = client.get(f"/api/invites/{token}").json()
    assert info == {"business": "Team Cafe", "email": "sam@teamcafe.com", "role": "agent"}
    assert client.post(f"/api/invites/{token}/accept", json={"password": "short"}).status_code == 422

    sam = client.post(f"/api/invites/{token}/accept", json={"name": "Sam", "password": "staff-pass-1"}).json()
    sh = {"Authorization": f"Bearer {sam['token']}"}
    assert sam["user"]["role"] == "agent" and sam["org"]["name"] == "Team Cafe"
    assert client.post(f"/api/invites/{token}/accept", json={"password": "staff-pass-1"}).status_code == 400  # one use
    login = client.post("/api/auth/login", json={"email": "sam@teamcafe.com", "password": "staff-pass-1"})
    assert login.status_code == 200 and login.json()["user"]["role"] == "agent"

    # Agents: day-to-day work yes ...
    for path in ("/api/tickets", "/api/documents", "/api/analytics", "/api/settings", "/api/eval/cases"):
        assert client.get(path, headers=sh).status_code == 200, path
    assert client.post("/api/ask", json={"question": "hello"}, headers=sh).status_code == 200
    # ... changes to the business no.
    files = {"files": ("a.md", b"# Hours\nOpen 9 to 5 every day.", "text/markdown")}
    blocked = [
        client.post("/api/documents", files=files, headers=sh),
        client.patch("/api/settings", json={"greeting": "hacked"}, headers=sh),
        client.get("/api/contracts", headers=sh),
        client.get("/api/research", headers=sh),
        client.post("/api/eval/run", headers=sh),
        client.get("/api/team", headers=sh),
        client.post("/api/team/invites", json={"email": "x@y.com", "role": "agent"}, headers=sh),
    ]
    assert [r.status_code for r in blocked] == [403] * len(blocked)
    team = client.get("/api/team", headers=h).json()
    assert [m["role"] for m in team["members"]] == ["owner", "agent"] and team["invites"] == []


def test_role_rules_protect_owners(client):
    boss = signup(client, "Rules Bakery", "boss@rulesbakery.com")
    h = boss["headers"]
    ada, _ = _join(client, h, "ada@rulesbakery.com", "admin", "Ada")
    ah = ada["headers"]
    ada_id, boss_id = ada["user"]["id"], boss["user"]["id"]

    # Admins manage agents and admins, but not owners.
    assert (
        client.post("/api/team/invites", json={"email": "o@rulesbakery.com", "role": "owner"}, headers=ah).status_code
        == 400
    )
    agent, _ = _join(client, ah, "al@rulesbakery.com", "agent", "Al")
    assert (
        client.patch(f"/api/team/members/{agent['user']['id']}", json={"role": "owner"}, headers=ah).status_code == 400
    )
    assert client.patch(f"/api/team/members/{boss_id}", json={"role": "agent"}, headers=ah).status_code == 400
    assert client.delete(f"/api/team/members/{boss_id}", headers=ah).status_code == 400
    assert client.patch(f"/api/team/members/{ada_id}", json={"role": "owner"}, headers=ah).status_code == 400  # self

    # Nobody removes themselves; the last owner can't be demoted.
    assert client.delete(f"/api/team/members/{boss_id}", headers=h).status_code == 400
    assert client.patch(f"/api/team/members/{ada_id}", json={"role": "owner"}, headers=h).status_code == 200
    assert (
        client.patch(f"/api/team/members/{boss_id}", json={"role": "admin"}, headers=ada["headers"]).status_code == 200
    )
    # Boss is now an admin; Ada is the only owner and can't lose that.
    assert client.get("/api/auth/me", headers=h).json()["user"]["role"] == "admin"
    assert client.patch(f"/api/team/members/{ada_id}", json={"role": "agent"}, headers=h).status_code == 400

    # Removing someone ends their login at once.
    assert client.get("/api/tickets", headers=agent["headers"]).status_code == 200
    assert client.delete(f"/api/team/members/{agent['user']['id']}", headers=h).status_code == 204
    assert client.get("/api/tickets", headers=agent["headers"]).status_code == 401

    # Another business can't touch these members.
    other = signup(client, "Other Bakery", "boss@otherbakery.com")
    assert client.delete(f"/api/team/members/{ada_id}", headers=other["headers"]).status_code == 404
    assert (
        client.patch(f"/api/team/members/{ada_id}", json={"role": "agent"}, headers=other["headers"]).status_code == 404
    )


def test_invite_edge_cases_and_password_change(client):
    boss = signup(client, "Edge Florist", "boss@edgeflorist.com")
    h = boss["headers"]

    # An email that already has an account can't be invited.
    r = client.post("/api/team/invites", json={"email": "boss@edgeflorist.com", "role": "agent"}, headers=h)
    assert r.status_code == 400

    # Inviting again replaces the old link; cancelled and expired links stop working.
    first = client.post("/api/team/invites", json={"email": "kim@edgeflorist.com", "role": "agent"}, headers=h).json()
    second = client.post("/api/team/invites", json={"email": "kim@edgeflorist.com", "role": "admin"}, headers=h).json()
    old_token, new_token = first["link"].split("=")[1], second["link"].split("=")[1]
    assert client.get(f"/api/invites/{old_token}").status_code == 404
    assert client.get(f"/api/invites/{new_token}").json()["role"] == "admin"
    assert len(client.get("/api/team", headers=h).json()["invites"]) == 1
    assert client.delete(f"/api/team/invites/{second['id']}", headers=h).status_code == 204
    assert client.get(f"/api/invites/{new_token}").status_code == 404

    third = client.post("/api/team/invites", json={"email": "kim@edgeflorist.com", "role": "agent"}, headers=h).json()
    with session.SessionLocal() as db:
        inv = db.get(Invite, third["id"])
        inv.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    token = third["link"].split("=")[1]
    assert client.post(f"/api/invites/{token}/accept", json={"password": "staff-pass-1"}).status_code == 400
    assert client.get("/api/invites/not-a-real-token").status_code == 404

    # Changing your password.
    bad = client.post(
        "/api/auth/password", json={"current_password": "wrong", "new_password": "new-pass-123"}, headers=h
    )
    assert bad.status_code == 400
    ok = client.post(
        "/api/auth/password", json={"current_password": "correct-horse-1", "new_password": "new-pass-123"}, headers=h
    )
    assert ok.status_code == 200
    # This device gets a fresh login; the old one is ended.
    assert client.get("/api/auth/me", headers=h).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {ok.json()['token']}"}).status_code == 200
    assert (
        client.post("/api/auth/login", json={"email": "boss@edgeflorist.com", "password": "new-pass-123"}).status_code
        == 200
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": "boss@edgeflorist.com", "password": "correct-horse-1"}
        ).status_code
        == 401
    )
