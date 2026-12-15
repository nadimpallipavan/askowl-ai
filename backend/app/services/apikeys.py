"""API keys: how a business's own website, app or back office calls the AskOwl API.

A key looks like aok_<43 random characters>. It's shown once when created; only its SHA-256 hash is kept, so
a database leak can't reveal keys. Keys can be revoked at any time, and each records when it was last used.
Keys belong to the business, not a person, so they keep working when staff change; any admin can revoke them.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ApiKey, Organization, User

PREFIX = "aok_"
MAX_KEYS = 20


class ApiKeyError(ValueError):
    pass


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create(db: Session, org: Organization, name: str, by: User | None = None) -> tuple[ApiKey, str]:
    name = " ".join((name or "").split())[:80]
    if not name:
        raise ApiKeyError("Give the key a name, like Website or Booking app.")
    active = db.scalars(select(ApiKey).where(ApiKey.org_id == org.id, ApiKey.revoked_at.is_(None))).all()
    if len(active) >= MAX_KEYS:
        raise ApiKeyError(f"A business can have up to {MAX_KEYS} keys. Revoke one you no longer use.")
    key = PREFIX + secrets.token_urlsafe(32)
    row = ApiKey(org_id=org.id, name=name, prefix=key[:8], key_hash=_hash(key), created_by_id=by.id if by else None)
    db.add(row)
    db.commit()
    return row, key


def find(db: Session, key: str) -> ApiKey | None:
    if not key or not key.startswith(PREFIX) or len(key) > 100:
        return None
    row = db.scalar(select(ApiKey).where(ApiKey.key_hash == _hash(key)))
    if row is None or row.revoked_at is not None:
        return None
    return row


def touch(db: Session, row: ApiKey) -> None:
    """Record use, at most once a minute (no database write on every request)."""
    now = datetime.now(UTC)
    last = row.last_used_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    if last is None or now - last > timedelta(minutes=1):
        row.last_used_at = now
        db.commit()


def revoke(db: Session, org: Organization, key_id: int) -> ApiKey:
    row = db.get(ApiKey, key_id)
    if not row or row.org_id != org.id:
        raise LookupError
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        db.commit()
    return row


def listing(db: Session, org: Organization) -> list[dict]:
    rows = db.scalars(select(ApiKey).where(ApiKey.org_id == org.id).order_by(ApiKey.id.desc()))
    return [to_dict(r) for r in rows]


def to_dict(r: ApiKey) -> dict:
    return {
        "id": r.id,
        "name": r.name,
        "prefix": r.prefix,
        "created_at": r.created_at.isoformat(),
        "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
        "revoked": r.revoked_at is not None,
    }
