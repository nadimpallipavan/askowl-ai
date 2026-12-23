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
PROFILE = Path(__file__).resolve().parent.parent / "content" / "askowl-site.json"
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
    _apply_profile(db, org)
    body = _fill(FAQ.read_text(encoding="utf-8"))
    version = "builtin:" + hashlib.sha256(body.encode()).hexdigest()[:16]
    old = db.scalars(select(Document).where(Document.org_id == org.id, Document.filename == FILENAME)).all()
    if len(old) == 1 and old[0].source_url == version:
        return "unchanged"
    for doc in old:
        documents.delete_document(db, org, doc)
    documents.add_text(db, org, FILENAME, body, "text/markdown", source_url=version)
    log.info("AskOwl FAQ %s in %s", "updated" if old else "added", org.slug)
    return "updated" if old else "added"


def _fill(body: str) -> str:
    """Links and contact details for this server, so the homepage chat can send people to sign up."""
    base = config.PUBLIC_BASE_URL.rstrip("/")
    body = body.replace("{signup_url}", f"{base}/app/#signup")
    if config.CONTACT_EMAIL:
        return body.replace("{contact_email}", config.CONTACT_EMAIL)
    return body.replace(" You can also email {contact_email}.", "")


def _apply_profile(db: Session, org: Organization) -> None:
    """How AskOwl's own homepage chat presents itself: its proper name, a greeting for people thinking of
    signing up, and no questions only an existing customer could answer (like an account number)."""
    if not PROFILE.exists():
        return
    import json

    from app.services import intake

    p = json.loads(PROFILE.read_text(encoding="utf-8"))
    asks = json.dumps(intake.parse(p["intake_questions"])) if "intake_questions" in p else None
    want = {"name": p.get("name"), "greeting": p.get("greeting"), "ai_tone": p.get("ai_tone"), "intake_questions": asks}
    changed = [k for k, v in want.items() if v is not None and getattr(org, k) != v]
    for k in changed:
        setattr(org, k, want[k])
    if changed:
        db.commit()
        log.info("AskOwl homepage chat profile updated: %s", ", ".join(changed))
