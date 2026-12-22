"""WhatsApp, Facebook Messenger and Instagram messages in the same Inbox as the website chat.

How it fits together:
- The server has one Meta app (META_APP_SECRET, META_VERIFY_TOKEN). Its webhook is
  {PUBLIC_BASE_URL}/api/channels/meta; every delivery is checked against the app secret.
- A business connects its WhatsApp number (phone number ID), Facebook Page (Page ID) or Instagram account
  (account ID) with an access token from Meta. The token is checked with Meta, then stored encrypted.
- A customer's message becomes a chat (channel "whatsapp", "messenger" or "instagram") answered by AskOwl
  exactly like the website chat (conversation.respond). Everything AskOwl or the team then says in that chat
  is sent back through Meta (chats.add calls dispatch()). Photos and PDFs come in and go out too.
- Meta only lets a business reply within 24 hours of the customer's last message; a later reply fails
  and the error shows on the connection.
"""

import base64
import hashlib
import hmac
import logging
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import ChannelEvent, ChannelLink, Chat, ChatFile, ChatMessage, Organization
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

KINDS = {"whatsapp": "WhatsApp", "messenger": "Messenger", "instagram": "Instagram"}
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="channels")


class ChannelError(Exception):
    """A rule was broken; the message is safe to show."""


def enabled() -> bool:
    """The server's Meta app is set up (without it nothing can come in)."""
    return bool(config.META_APP_SECRET and config.META_VERIFY_TOKEN)


def webhook_url() -> str:
    return f"{config.PUBLIC_BASE_URL.rstrip('/')}/api/channels/meta"


# ---------------- Tokens ----------------
def _fernet() -> Fernet:
    key = hashlib.sha256(("channel-tokens:" + config.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def seal(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()


def unseal(sealed: str) -> str:
    try:
        return _fernet().decrypt(sealed.encode()).decode()
    except (InvalidToken, ValueError):
        return ""


# ---------------- Meta's Graph API ----------------
def _graph(method: str, path: str, token: str, **kw) -> dict:
    """One call to Meta. Raises ChannelError with Meta's own message when it fails."""
    try:
        with httpx.Client(timeout=15, follow_redirects=False) as client:
            r = client.request(method, f"{config.META_GRAPH_URL}/{path.lstrip('/')}",
                               headers={"Authorization": f"Bearer {token}"}, **kw)  # fmt: skip
    except httpx.HTTPError as e:
        raise ChannelError("Couldn't reach Meta. Try again in a minute.") from e
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400:
        msg = (body.get("error") or {}).get("message") if isinstance(body, dict) else ""
        raise ChannelError(f"Meta said: {msg or r.status_code}"[:300])
    return body if isinstance(body, dict) else {}


def _identify(kind: str, external_id: str, token: str) -> str:
    """Check the ID and token with Meta; returns the number, page or account name for people."""
    if kind == "whatsapp":
        b = _graph("GET", external_id, token, params={"fields": "display_phone_number,verified_name"})
        return " · ".join(x for x in (b.get("display_phone_number"), b.get("verified_name")) if x)
    if kind == "messenger":
        return _graph("GET", external_id, token, params={"fields": "name"}).get("name", "")
    b = _graph("GET", external_id, token, params={"fields": "username,name"})
    return "@" + b["username"] if b.get("username") else b.get("name", "")


# ---------------- Connections ----------------
def to_dict(link: ChannelLink) -> dict:
    return {
        "id": link.id,
        "kind": link.kind,
        "kind_name": KINDS[link.kind],
        "external_id": link.external_id,
        "label": link.label,
        "active": link.active,
        "last_error": link.last_error,
        "last_message_at": link.last_message_at.isoformat() if link.last_message_at else None,
        "created_at": link.created_at.isoformat(),
    }


def list_for(db: Session, org: Organization) -> list[ChannelLink]:
    return db.scalars(select(ChannelLink).where(ChannelLink.org_id == org.id).order_by(ChannelLink.id)).all()


def connect(db: Session, org: Organization, kind: str, external_id: str, token: str) -> ChannelLink:
    if kind not in KINDS:
        raise ChannelError("Choose WhatsApp, Messenger or Instagram.")
    external_id, token = (external_id or "").strip(), (token or "").strip()
    if not external_id.isdigit() or len(external_id) > 40:
        raise ChannelError("The ID is the long number Meta shows for it (digits only).")
    if len(token) < 20:
        raise ChannelError("Paste the access token from Meta.")
    taken = db.scalar(select(ChannelLink).where(ChannelLink.kind == kind, ChannelLink.external_id == external_id))
    if taken and taken.org_id != org.id:
        raise ChannelError("That account is already connected to another business.")
    label = _identify(kind, external_id, token)
    link = taken or ChannelLink(org_id=org.id, kind=kind, external_id=external_id)
    link.label, link.token_enc, link.active, link.last_error = label[:100], seal(token), True, ""
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


def get(db: Session, org: Organization, link_id: int) -> ChannelLink:
    link = db.get(ChannelLink, link_id)
    if not link or link.org_id != org.id:
        raise LookupError
    return link


def disconnect(db: Session, link: ChannelLink) -> None:
    db.delete(link)
    db.commit()


# ---------------- Coming in ----------------
def signature_ok(body: bytes, header: str) -> bool:
    if not config.META_APP_SECRET or not header.startswith("sha256="):
        return False
    good = hmac.new(config.META_APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, header[7:])


def parse(payload: dict) -> list[dict]:
    """Meta's delivery as simple messages: {kind, account, user, name, mid, text, media}.
    media: {"id"} (WhatsApp, fetched later) or {"url"} (Messenger/Instagram), plus "name"."""
    out: list[dict] = []
    obj = payload.get("object")
    for entry in payload.get("entry") or []:
        if obj == "whatsapp_business_account":
            for change in entry.get("changes") or []:
                v = change.get("value") or {}
                account = str((v.get("metadata") or {}).get("phone_number_id", ""))
                names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in v.get("contacts") or []}
                for m in v.get("messages") or []:
                    user = str(m.get("from", ""))
                    item = {"kind": "whatsapp", "account": account, "user": user, "name": names.get(user, ""),
                            "mid": m.get("id", ""), "text": "", "media": None}  # fmt: skip
                    t = m.get("type")
                    if t == "text":
                        item["text"] = (m.get("text") or {}).get("body", "")
                    elif t in ("image", "document"):
                        part = m.get(t) or {}
                        item["text"] = part.get("caption", "")
                        item["media"] = {"id": part.get("id", ""), "name": part.get("filename") or t}
                    elif t == "button":
                        item["text"] = (m.get("button") or {}).get("text", "")
                    elif t == "interactive":
                        i = m.get("interactive") or {}
                        item["text"] = (i.get("button_reply") or i.get("list_reply") or {}).get("title", "")
                    if item["text"] or item["media"]:
                        out.append(item)
        elif obj in ("page", "instagram"):
            kind = "messenger" if obj == "page" else "instagram"
            account = str(entry.get("id", ""))
            for ev in entry.get("messaging") or []:
                msg = ev.get("message") or {}
                if not msg or msg.get("is_echo"):
                    continue  # the business's own messages come back as echoes
                item = {"kind": kind, "account": account, "user": str((ev.get("sender") or {}).get("id", "")),
                        "name": "", "mid": msg.get("mid", ""), "text": msg.get("text", ""), "media": None}  # fmt: skip
                for a in msg.get("attachments") or []:
                    if a.get("type") in ("image", "file") and (a.get("payload") or {}).get("url"):
                        item["media"] = {"url": a["payload"]["url"], "name": a.get("type")}
                        break
                if item["text"] or item["media"]:
                    out.append(item)
    return [m for m in out if m["user"] and m["account"] and m["mid"]]


def receive(payload: dict) -> int:
    """Queue every customer message in a delivery; returns how many."""
    items = parse(payload)
    for item in items:
        try:
            _pool.submit(handle, item)
        except RuntimeError:
            pass
    return len(items)


def _first_time(db: Session, mid: str) -> bool:
    db.add(ChannelEvent(mid=mid[:160]))
    try:
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False


def _chat_for(db: Session, org: Organization, link: ChannelLink, item: dict, lang: str) -> Chat:
    from app.services import chats

    chat = db.scalar(
        select(Chat)
        .where(
            Chat.org_id == org.id, Chat.channel == link.kind, Chat.channel_user == item["user"], Chat.status != "closed"
        )  # fmt: skip
        .order_by(Chat.id.desc())
        .limit(1)
    )
    if chat:
        return chat
    chat, _key = chats.start(db, org, "", lang)  # the key isn't needed: Meta says who the customer is
    chat.channel, chat.channel_user, chat.channel_link_id = link.kind, item["user"], link.id
    chat.visitor_id = f"{link.kind}:{item['user']}"[:40]
    chat.device = KINDS[link.kind]
    if link.kind == "whatsapp":
        chat.visitor_contact = "+" + item["user"].lstrip("+")
    chat.visitor_name = (item.get("name") or "")[:100]
    db.commit()
    return chat


def _download(link: ChannelLink, media: dict) -> bytes | None:
    from app.services import files

    token = unseal(link.token_enc)
    try:
        if media.get("id"):  # WhatsApp: ask Meta for a short-lived address first
            url = _graph("GET", media["id"], token).get("url", "")
            headers = {"Authorization": f"Bearer {token}"}
        else:
            url, headers = media.get("url", ""), {}
        if not url.startswith("https://"):
            return None
        with httpx.Client(timeout=20, follow_redirects=True) as client:
            with client.stream("GET", url, headers=headers) as r:
                if r.status_code >= 400:
                    return None
                data = b""
                for chunk in r.iter_bytes():
                    data += chunk
                    if len(data) > files.MAX_BYTES:
                        return None
                return data
    except (ChannelError, httpx.HTTPError):
        log.warning("couldn't download a %s attachment", link.kind)
        return None


def handle(item: dict) -> None:
    """Answer one customer message (runs in the background)."""
    from app.services import chats, conversation, i18n, plans, privacy

    with SessionLocal() as db:
        try:
            link = db.scalar(
                select(ChannelLink).where(ChannelLink.kind == item["kind"], ChannelLink.external_id == item["account"])
            )
            if not link or not link.active or not _first_time(db, item["mid"]):
                return
            org = db.get(Organization, link.org_id)
            if not org or not plans.paid(org):
                return
            link.last_message_at = datetime.now(timezone.utc)
            db.commit()
            text = (item.get("text") or "").strip()[:2000]
            existing = db.scalar(
                select(Chat.id).where(
                    Chat.org_id == org.id,
                    Chat.channel == link.kind,
                    Chat.channel_user == item["user"],
                    Chat.status != "closed",
                )  # fmt: skip
            )
            prev = db.get(Chat, existing) if existing else None
            lang = conversation.choose_lang(org, prev, text) if text else (prev.lang if prev else "en")
            chat = _chat_for(db, org, link, item, lang)
            if chat.lang != lang:
                chat.lang = lang
                db.commit()
            if item.get("media"):
                data = _download(link, item["media"])
                if data:
                    try:
                        chats.visitor_file(db, chat, data, item["media"].get("name", "file"), text)
                        return
                    except chats.ChatError as e:
                        chats.add(db, chat, "ai", i18n.say(lang, str(e)))
                        return
                if not text:
                    return
            text, _removed = privacy.scrub_message(text)
            chats.add(db, chat, "visitor", text)
            conversation.respond(db, org, chat, text, lang, booking_form=False)
        except Exception:  # noqa: BLE001 - one bad message must never stop the others
            log.exception("handling a %s message failed", item.get("kind"))


# ---------------- Going out ----------------
def dispatch(message_id: int) -> None:
    """Send a message AskOwl or the team added to a WhatsApp/Messenger/Instagram chat (in the background)."""
    try:
        _pool.submit(send, message_id)
    except RuntimeError:
        pass


def _payload(kind: str, user: str, text: str, file: ChatFile | None) -> dict:
    from app.services import files

    if kind == "whatsapp":
        base = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": user}
        if file:
            if file.mime in files.IMAGE_TYPES:
                return base | {"type": "image", "image": {"link": files.url(file.token)}}
            return base | {"type": "document", "document": {"link": files.url(file.token), "filename": file.name}}
        return base | {"type": "text", "text": {"body": text[:4096], "preview_url": False}}
    base = {"recipient": {"id": user}, "messaging_type": "RESPONSE"}
    if file:
        kind_ = "image" if file.mime in files.IMAGE_TYPES else "file"
        return base | {"message": {"attachment": {"type": kind_, "payload": {"url": files.url(file.token)}}}}
    return base | {"message": {"text": text[:2000]}}


def send(message_id: int) -> bool:
    with SessionLocal() as db:
        m = db.get(ChatMessage, message_id)
        chat = db.get(Chat, m.chat_id) if m else None
        if not m or not chat or chat.channel == "web" or m.sender == "visitor":
            return False
        link = db.get(ChannelLink, chat.channel_link_id) if chat.channel_link_id else None
        if not link or not link.active:
            return False
        token = unseal(link.token_enc)
        file = db.get(ChatFile, m.file_id) if m.file_id else None
        path = f"{link.external_id}/messages"
        try:
            if file:
                _graph("POST", path, token, json=_payload(link.kind, chat.channel_user, "", file))
                from app.services import files

                if m.text and m.text != files.label(file):  # a caption goes as its own message
                    _graph("POST", path, token, json=_payload(link.kind, chat.channel_user, m.text, None))
            else:
                _graph("POST", path, token, json=_payload(link.kind, chat.channel_user, m.text, None))
        except ChannelError as e:
            link.last_error = str(e)[:300]
            db.commit()
            log.warning("sending a %s message failed: %s", link.kind, e)
            return False
        if link.last_error:
            link.last_error = ""
            db.commit()
        return True


def sweep(db: Session) -> None:
    """Forget handled message ids after a week (Meta stops retrying long before)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    db.execute(delete(ChannelEvent).where(ChannelEvent.created_at < cutoff))
    db.commit()


def new_verify_token() -> str:
    return secrets.token_urlsafe(24)
