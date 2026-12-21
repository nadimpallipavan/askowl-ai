"""Photos and PDFs sent in a chat: by the customer from the website chat or a messaging app, or by the team.

Only real JPEG, PNG, GIF, WebP and PDF files are accepted, checked by their first bytes (not the name the
sender gave), up to MAX_BYTES each. They're kept in the database for KEEP_DAYS, then deleted. A file is
opened through a link with its own random token, served so a browser never runs anything in it.
"""

import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, load_only

from app.core import config
from app.db.models import Chat, ChatFile, ChatMessage

MAX_BYTES = 5 * 1024 * 1024
MAX_PER_CHAT = 10
KEEP_DAYS = 90
IMAGE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")
EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
    "application/pdf": "pdf",
}


class FileError(Exception):
    """A rule was broken; the message is safe to show."""


def sniff(data: bytes) -> str | None:
    """The real type from the first bytes, or None if it isn't one we accept."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:5] == b"%PDF-":
        return "application/pdf"
    return None


def clean_name(name: str, mime: str) -> str:
    base = re.sub(r"[^\w .()-]+", "", (name or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]).strip(" .") or "file"
    stem = base.rsplit(".", 1)[0][:80] if "." in base else base[:80]
    return f"{stem}.{EXTENSIONS[mime]}"


def save(db: Session, chat: Chat, data: bytes, name: str) -> ChatFile:
    if not data:
        raise FileError("That file is empty.")
    if len(data) > MAX_BYTES:
        raise FileError("Files can be up to 5 MB.")
    mime = sniff(data)
    if not mime:
        raise FileError("Send a photo (JPG, PNG, GIF, WebP) or a PDF.")
    count = db.scalar(select(func.count(ChatFile.id)).where(ChatFile.chat_id == chat.id)) or 0
    if count >= MAX_PER_CHAT:
        raise FileError(f"A chat can have up to {MAX_PER_CHAT} files.")
    f = ChatFile(
        org_id=chat.org_id,
        chat_id=chat.id,
        token=secrets.token_urlsafe(24),
        name=clean_name(name, mime),
        mime=mime,
        size=len(data),
        data=data,
    )
    db.add(f)
    db.commit()
    db.refresh(f)
    return f


def url(token: str) -> str:
    return f"{config.PUBLIC_BASE_URL.rstrip('/')}/api/files/{token}"


def info(f: ChatFile) -> dict:
    return {"url": url(f.token), "name": f.name, "mime": f.mime, "size": f.size, "image": f.mime in IMAGE_TYPES}


def infos(db: Session, ids: set[int]) -> dict[int, dict]:
    """Link details for these files, without loading their contents."""
    if not ids:
        return {}
    rows = db.scalars(
        select(ChatFile)
        .options(load_only(ChatFile.id, ChatFile.token, ChatFile.name, ChatFile.mime, ChatFile.size))
        .where(ChatFile.id.in_(ids))
    ).all()
    return {f.id: info(f) for f in rows}


def by_token(db: Session, token: str) -> ChatFile | None:
    if not token or len(token) > 48:
        return None
    return db.scalar(select(ChatFile).where(ChatFile.token == token))


def label(f: ChatFile) -> str:
    """The message text for a file sent without words."""
    return ("📷 " if f.mime in IMAGE_TYPES else "📄 ") + f.name


def sweep(db: Session) -> int:
    """Delete files older than KEEP_DAYS (the chat keeps saying a file was sent)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    old = db.scalars(select(ChatFile.id).where(ChatFile.created_at < cutoff)).all()
    if not old:
        return 0
    db.execute(ChatMessage.__table__.update().where(ChatMessage.file_id.in_(old)).values(file_id=None))
    db.execute(delete(ChatFile).where(ChatFile.id.in_(old)))
    db.commit()
    return len(old)
