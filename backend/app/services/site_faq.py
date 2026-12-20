"""AskOwl's own FAQ (app/content/askowl-faq.md), kept up to date in the business that powers the chat on
AskOwl's homepage (DEMO_BUSINESS). It ships with the code, so when plans or features change, the homepage
chatbot learns it on the next deploy. Only that one business is touched, and only this one document."""

import hashlib
import logging
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Document, Organization
from app.services import documents

log = logging.getLogger(__name__)

FAQ = Path(__file__).resolve().parent.parent / "content" / "askowl-faq.md"
FILENAME = "AskOwl FAQ (built in).md"


@contextmanager
def _one_worker_at_a_time(db: Session):
    """The server runs two workers that start together: only one may change the FAQ at a time (Postgres
    advisory lock on its own connection, since the work commits in between). SQLite runs one worker."""
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        yield
        return
    with bind.connect() as lock:
        lock.execute(text("SELECT pg_advisory_lock(4242001)"))
        try:
            yield
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(4242001)"))
            lock.commit()


def sync(db: Session) -> str:
    """Add or refresh the built-in FAQ. Returns what happened ("added", "updated", "unchanged", "off")."""
    if not config.DEMO_BUSINESS or not FAQ.exists():
        return "off"
    with _one_worker_at_a_time(db):
        return _sync(db)


def _sync(db: Session) -> str:
    org = db.scalar(select(Organization).where(Organization.slug == config.DEMO_BUSINESS))
    if org is None:
        log.warning("DEMO_BUSINESS %r doesn't exist, so the AskOwl FAQ wasn't added", config.DEMO_BUSINESS)
        return "off"
    body = FAQ.read_text(encoding="utf-8")
    version = "builtin:" + hashlib.sha256(body.encode()).hexdigest()[:16]
    old = db.scalars(select(Document).where(Document.org_id == org.id, Document.filename == FILENAME)).all()
    if len(old) == 1 and old[0].source_url == version:
        return "unchanged"
    for doc in old:
        documents.delete_document(db, org, doc)
    documents.add_text(db, org, FILENAME, body, "text/markdown", source_url=version)
    log.info("AskOwl FAQ %s in %s", "updated" if old else "added", org.slug)
    return "updated" if old else "added"
