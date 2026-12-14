"""Meaning-based search (needs the local models; skipped when they aren't installed)."""

import json
import pathlib

import pytest

from app.core import config
from app.db.models import Organization
from app.services import rag, semantic

DATA = pathlib.Path(__file__).parent / "data" / "reworded_questions.json"


@pytest.fixture
def meaning_on(client):
    # Only when the models are already downloaded (`make benchmark` or the Docker image does that),
    # so the normal test run never downloads 150 MB.
    if not config.MODELS_DIR.is_dir() or not any(config.MODELS_DIR.iterdir()):
        pytest.skip("meaning-search models not downloaded")
    config.SEMANTIC_SEARCH = "on"
    if not semantic.available():
        config.SEMANTIC_SEARCH = "off"
        pytest.skip("meaning-search models not installed")
    rag._cache.clear()  # noqa: SLF001
    yield
    config.SEMANTIC_SEARCH = "off"
    rag._cache.clear()  # noqa: SLF001


def test_pack_round_trip():
    import numpy as np

    v = np.arange(4, dtype=np.float32)
    assert (semantic.unpack(semantic.pack(v)) == v).all()
    assert semantic.unpack("other-model|AAAA") is None
    assert semantic.unpack("") is None


def test_off_means_keyword_only(client):
    assert semantic.available() is False
    assert semantic.status() == "off"


def test_reworded_questions_answered_without_wrong_answers(client, meaning_on):
    from app.db import session

    cases = json.loads(DATA.read_text())["demo_streaming"]
    with session.SessionLocal() as db:
        from app.db.models import User
        from app.services.orgs import DEMO_EMAIL

        org = db.get(Organization, db.query(User).filter_by(email=DEMO_EMAIL).one().org_id)
        right = wrong = 0
        for c in cases:
            a = rag.answer(db, org, c["question"])
            assert a.mode == "hybrid"
            if c.get("should_handoff"):
                ok = a.handoff
            elif a.handoff:
                continue
            else:
                ok = all(k.lower() in a.answer.lower() for k in c["expected_keywords"])
            right += ok
            wrong += not ok
        assert wrong == 0
        assert right >= 4  # keyword search alone gets fewer of these
        # vectors are saved, so the next start doesn't recalculate them
        from app.db.models import Chunk

        assert all(ch.semantic_vec for ch in db.query(Chunk).filter_by(org_id=org.id))
