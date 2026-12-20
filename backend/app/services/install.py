"""Is the chat installed on the business's own website? The widget asks for its settings each time a page
with it loads (/api/public/<slug>/config): we note the website it came from (the browser's Origin, or
Referer), at most every few minutes, so the dashboard can say "Live on example.com, seen 2 minutes ago"."""

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Organization, VoiceCall

_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
EVERY = timedelta(minutes=5)


def _host(value: str) -> str:
    try:
        host = (urlparse(value).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    return host if len(host) <= 255 and _HOST.match(host) else ""


def own_host() -> str:
    return _host(config.PUBLIC_BASE_URL)


def seen(db: Session, org: Organization, origin: str, referer: str, now: datetime | None = None) -> None:
    """The chat loaded on a page: remember the website (not AskOwl's own test page)."""
    host = _host(origin) or _host(referer)
    if not host or host == own_host() or host in ("localhost",) or host.endswith(".localhost"):
        return
    now = now or datetime.now(UTC)
    last = org.widget_seen_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    if org.widget_seen_host == host and last is not None and now - last < EVERY:
        return  # recently noted: no write on every page view
    org.widget_seen_host, org.widget_seen_at = host, now
    db.commit()


def status(org: Organization) -> dict:
    at = org.widget_seen_at
    if at is not None and at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return {"widget_host": org.widget_seen_host or "", "widget_seen_at": at.isoformat() if at else None}


def phone_connected(db: Session, org: Organization) -> bool:
    """An AskOwl number, or a real call has come in (a number from their own phone company)."""
    from app.services import numbers

    if numbers.live(db, org):
        return True
    real = select(VoiceCall.id).where(VoiceCall.org_id == org.id, VoiceCall.provider != "test").limit(1)
    return db.scalar(real) is not None
