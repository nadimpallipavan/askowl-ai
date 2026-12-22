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


# ---------------- "Check my website": is the chat code on the page, and right? ----------------
def check(org: Organization, url: str) -> dict:
    """Open the owner's page (public addresses only, like research links) and look for their chat code.
    status: found | other_business | as_text | missing | error, with a plain message for the owner."""
    import httpx

    from app.services.research import FetchError, _check_public

    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    host = _host(url)
    if not host:
        return {"status": "error", "message": "That doesn't look like a website address, e.g. www.yourbusiness.com."}
    if host == own_host():
        return {"status": "error", "message": "That's AskOwl's own site. Enter your business's website address."}
    try:
        current, html = url, ""
        with httpx.Client(timeout=10, follow_redirects=False, headers={"User-Agent": "AskOwlInstallCheck/1.0"}) as c:
            for _ in range(4):
                _check_public(current)
                r = c.get(current)
                if r.is_redirect and r.headers.get("location"):
                    from urllib.parse import urljoin

                    current = urljoin(current, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    return {"status": "error", "message": f"Your website answered with error {r.status_code}."}
                html = r.text[:2_000_000]
                break
            else:
                return {"status": "error", "message": "Your website redirects too many times."}
    except FetchError as e:
        return {"status": "error", "message": str(e)}
    except httpx.HTTPError:
        return {"status": "error", "message": "Couldn't open your website (timeout or connection error)."}
    page = _host(current) or host
    tags = re.findall(r"<script\b[^>]*widget/widget\.js[^>]*>", html, re.I)
    mine = [t for t in tags if re.search(rf"data-business\s*=\s*[\"']{re.escape(org.slug)}[\"']", t)]
    if mine:
        return {"status": "found", "host": page,
                "message": f"Found it. Your chat code is on {page}. Open your website and the chat bubble "
                "appears in the bottom-right corner."}
    if tags:
        return {"status": "other_business", "host": page,
                "message": "There's an AskOwl chat code on this page, but for a different business. "
                "Copy your own code from step 1 and replace it."}
    if re.search(r"&lt;script[^&]*widget/widget\.js", html, re.I):
        return {"status": "as_text", "host": page,
                "message": "Your chat code was pasted as text, so it shows as writing instead of running. "
                "Paste it into a Custom code, Code injection or HTML box instead (see the steps for your site)."}
    return {"status": "missing", "host": page,
            "message": f"Your chat code isn't on {page} yet. Paste it using the steps below, publish your "
            "site, then check again. Some site builders take a minute to publish."}
