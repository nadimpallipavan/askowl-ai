"""The business's own chat logo: PNG, JPEG or WebP, checked by its first bytes (never SVG: it can run script)."""

import base64

from app.core import config
from app.db.models import Organization

MAX_BYTES = 300 * 1024
_KINDS = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)


class LogoError(ValueError):
    pass


def kind(data: bytes) -> str:
    for magic, mime in _KINDS:
        if data.startswith(magic):
            return mime
    if len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise LogoError("Please upload a PNG, JPG or WebP image.")


def save(org: Organization, data: bytes) -> None:
    if not data:
        raise LogoError("That file is empty.")
    if len(data) > MAX_BYTES:
        raise LogoError("Logos can be up to 300 KB. A square image around 256 × 256 pixels works best.")
    org.widget_logo_type = kind(data)
    org.widget_logo = base64.b64encode(data).decode("ascii")
    org.widget_logo_v = (org.widget_logo_v or 0) + 1


def clear(org: Organization) -> None:
    org.widget_logo, org.widget_logo_type = "", ""
    org.widget_logo_v = (org.widget_logo_v or 0) + 1


def data(org: Organization) -> tuple[bytes, str] | None:
    if not org.widget_logo:
        return None
    return base64.b64decode(org.widget_logo), org.widget_logo_type


def url(org: Organization) -> str:
    """Where the chat loads the logo from (empty when there's none)."""
    if not org.widget_logo:
        return ""
    return f"{config.PUBLIC_BASE_URL.rstrip('/')}/api/public/{org.slug}/logo?v={org.widget_logo_v}"
