"""This server's own public pages.

On some servers (Hostinger included) the server's own name points to an internal address from the inside,
so the private-network check refuses it even though it's the public homepage. Instead of opening that
check, pages on this server's own address (PUBLIC_BASE_URL) are read straight from the app itself
(INTERNAL_BASE_URL, http://127.0.0.1:8000 by default). Only public pages: the API, the phone hooks and
the dashboard are never read this way. Every other private or internal address stays blocked.
"""

from urllib.parse import urlparse

from app.core import config

NOT_PUBLIC = ("/api/", "/voice/", "/app/", "/docs", "/redoc", "/openapi.json")


def _host_port(url: str) -> tuple[str, int]:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host, p.port or (443 if p.scheme == "https" else 80)


def is_own(url: str) -> bool:
    """True when the address is this server's own public address (www. or not)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    own = _host_port(config.PUBLIC_BASE_URL)
    return bool(own[0]) and _host_port(url) == own


def is_public_page(url: str) -> bool:
    path = urlparse(url).path or "/"
    return not any(path == pre.rstrip("/") or path.startswith(pre) for pre in NOT_PUBLIC)


def internal(url: str) -> tuple[str, dict]:
    """The inside address to read an own page from, and the headers that make it look like the public request."""
    p = urlparse(url)
    target = config.INTERNAL_BASE_URL.rstrip("/") + (p.path or "/") + (f"?{p.query}" if p.query else "")
    return target, {"Host": p.netloc, "X-Forwarded-Proto": p.scheme}
