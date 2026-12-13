"""Shared test setup: every test run uses a throwaway database, never the real one."""

import pytest

from app.core import config


@pytest.fixture(autouse=True, scope="session")
def _isolated_db(tmp_path_factory):
    original = config.DB_PATH
    config.DB_PATH = tmp_path_factory.mktemp("db") / "test.db"
    yield
    config.DB_PATH = original
