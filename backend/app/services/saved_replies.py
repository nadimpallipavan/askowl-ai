"""Saved replies: ready answers the team inserts by typing "/" and a shortcut in the reply box (e.g. /hours).
{name} in a reply becomes the customer's first name."""

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Organization, SavedReply

MAX_PER_BUSINESS = 100


class SavedReplyError(Exception):
    """The message is safe to show."""


def _shortcut(raw: str) -> str:
    s = re.sub(r"[^a-z0-9-]+", "-", (raw or "").strip().lstrip("/").lower()).strip("-")[:30]
    if not s:
        raise SavedReplyError("Give it a shortcut, like hours or refund.")
    return s


def to_dict(r: SavedReply) -> dict:
    return {"id": r.id, "shortcut": r.shortcut, "title": r.title, "body": r.body}


def list_for(db: Session, org: Organization) -> list[dict]:
    rows = db.scalars(select(SavedReply).where(SavedReply.org_id == org.id).order_by(SavedReply.shortcut)).all()
    return [to_dict(r) for r in rows]


def _check(db: Session, org: Organization, shortcut: str, body: str, skip_id: int | None = None) -> None:
    if not body.strip():
        raise SavedReplyError("Write the reply first.")
    clash = db.scalar(
        select(SavedReply.id).where(
            SavedReply.org_id == org.id, SavedReply.shortcut == shortcut, SavedReply.id != (skip_id or 0)
        )
    )
    if clash:
        raise SavedReplyError(f"There's already a saved reply called /{shortcut}.")


def create(db: Session, org: Organization, shortcut: str, title: str, body: str) -> dict:
    count = db.scalar(select(func.count(SavedReply.id)).where(SavedReply.org_id == org.id)) or 0
    if count >= MAX_PER_BUSINESS:
        raise SavedReplyError(f"You can keep up to {MAX_PER_BUSINESS} saved replies.")
    s = _shortcut(shortcut)
    _check(db, org, s, body)
    r = SavedReply(org_id=org.id, shortcut=s, title=" ".join(title.split())[:80], body=body.strip()[:2000])
    db.add(r)
    db.commit()
    return to_dict(r)


def update(db: Session, org: Organization, reply_id: int, shortcut: str, title: str, body: str) -> dict:
    r = db.get(SavedReply, reply_id)
    if not r or r.org_id != org.id:
        raise LookupError
    s = _shortcut(shortcut)
    _check(db, org, s, body, skip_id=r.id)
    r.shortcut, r.title, r.body = s, " ".join(title.split())[:80], body.strip()[:2000]
    db.commit()
    return to_dict(r)


def delete(db: Session, org: Organization, reply_id: int) -> None:
    r = db.get(SavedReply, reply_id)
    if not r or r.org_id != org.id:
        raise LookupError
    db.delete(r)
    db.commit()


STARTERS = [
    ("hello", "Greeting", "Hi {name}, thanks for waiting! I'm here now. How can I help?"),
    ("moment", "One moment", "Thanks {name}, let me check that for you. One moment please."),
    ("thanks", "Closing", "Glad I could help, {name}! Is there anything else I can do for you today?"),
    ("callback", "Call back", "I'd be happy to call you about this. What's the best number and time to reach you?"),
]


def seed(db: Session, org: Organization) -> None:
    """A few starter replies the first time the team opens them, so the feature makes sense straight away."""
    if db.scalar(select(func.count(SavedReply.id)).where(SavedReply.org_id == org.id)):
        return
    for s, t, b in STARTERS:
        db.add(SavedReply(org_id=org.id, shortcut=s, title=t, body=b))
    db.commit()
