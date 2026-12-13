"""Shared test setup: every test session uses a throwaway database, never the real one."""

import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.db import session


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    import os

    config.DB_PATH = tmp_path_factory.mktemp("db") / "test.db"
    # Set TEST_DATABASE_URL to run the suite against Postgres (as in production).
    config.DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
    config.SEED_DEMO = True
    session.reset_engine()
    from app.main import app

    with TestClient(app) as c:  # runs startup: creates tables + demo business
        yield c
    session.reset_engine()


def signup(client, business: str, email: str) -> dict:
    r = client.post(
        "/api/auth/signup",
        json={"business_name": business, "email": email, "password": "correct-horse-1"},
    )
    assert r.status_code == 201, r.text
    data = r.json()
    data["headers"] = {"Authorization": f"Bearer {data['token']}"}
    return data


@pytest.fixture(scope="session")
def demo(client) -> dict:
    r = client.post("/api/auth/login", json={"email": "demo@askowl.ai", "password": "demo1234"})
    assert r.status_code == 200, r.text
    data = r.json()
    data["headers"] = {"Authorization": f"Bearer {data['token']}"}
    return data
