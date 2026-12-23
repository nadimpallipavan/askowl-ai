"""Live website chat: AskOwl answers, and someone on the team can join and reply in real time.

A chat starts with the visitor's first question. The widget gets a private key for it (only its SHA-256
is stored) and checks for new messages every few seconds while the page is open. Statuses:
  ai       AskOwl answers.
  waiting  AskOwl handed a question to the team; it keeps answering until someone joins.
  human    A team member joined: AskOwl stays quiet and the visitor's messages go to that person.
  closed   Ended by the team. A new question from the visitor starts a fresh chat.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Chat, ChatMessage, Organization, User

MAX_MESSAGES = 500  # per chat; protects against abuse
ONLINE_SECONDS = 25  # the widget checks in every few seconds; older than this = visitor left
APP_WINDOW_SECONDS = 24 * 3600  # WhatsApp/Messenger/Instagram: replies allowed this long after their message
LIST_HOURS = 48  # the inbox shows chats active in the last two days


class ChatError(Exception):
    """The message is safe to show."""


def _now() -> datetime:
    return datetime.now(UTC)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


# ---------------- Visitor side ----------------
def start(db: Session, org: Organization, page: str = "", lang: str = "en") -> tuple[Chat, str]:
    key = secrets.token_urlsafe(24)
    chat = Chat(org_id=org.id, key_hash=_hash(key), page=page[:300], lang=lang)
    db.add(chat)
    db.commit()
    db.refresh(chat)
    return chat, key


def for_visitor(db: Session, org: Organization, chat_id: int | None, key: str) -> Chat | None:
    """The visitor's open chat, or None if it doesn't exist, the key is wrong, or it was ended."""
    if not chat_id or not key:
        return None
    chat = db.get(Chat, chat_id)
    if not chat or chat.org_id != org.id or not secrets.compare_digest(chat.key_hash, _hash(key)):
        return None
    return None if chat.status == "closed" else chat


def visitor_chat(db: Session, org: Organization, chat_id: int, key: str) -> Chat:
    """Like for_visitor, but ended chats are returned too (so the widget can show "The chat has ended")."""
    chat = db.get(Chat, chat_id)
    if not chat or chat.org_id != org.id or not key or not secrets.compare_digest(chat.key_hash, _hash(key)):
        raise LookupError
    return chat


def add(
    db: Session, chat: Chat, sender: str, text: str, author: User | None = None, ticket_id=None, file_id=None
) -> ChatMessage:
    count = db.scalar(select(func.count(ChatMessage.id)).where(ChatMessage.chat_id == chat.id)) or 0
    if count >= MAX_MESSAGES:
        raise ChatError("This chat is too long. Please start a new one.")
    m = ChatMessage(
        chat_id=chat.id,
        org_id=chat.org_id,
        sender=sender,
        author_id=author.id if author else None,
        text=text.strip()[:2000],
        ticket_id=ticket_id,
        file_id=file_id,
    )
    db.add(m)
    chat.last_message_at = _now()
    if sender == "visitor":
        chat.visitor_seen_at = _now()
    db.commit()
    db.refresh(m)
    if sender == "visitor" and chat.status == "human":
        from app.services import push

        push.chat_message(db, chat, m.text)  # tell the team member who's in the chat
    if sender == "agent" and chat.channel == "api":
        from app.services import webhooks  # the business's own app shows the team's reply

        name = author.name if author else ""
        webhooks.emit(db, chat.org_id, "conversation.message",
                      {"conversation_id": chat.id, "message_id": m.id, "sender": "agent", "name": name,
                       "text": m.text, "customer": chat.channel_user})  # fmt: skip
    elif sender != "visitor" and (chat.channel or "web") not in ("web", "api"):
        from app.services import channels

        channels.dispatch(m.id)  # WhatsApp / Messenger / Instagram: send it there too
    return m


def history(db: Session, chat: Chat, limit: int = 8) -> list[tuple[str, str]]:
    """The chat so far, before the visitor's newest message, for understanding follow-up questions."""
    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.chat_id == chat.id, ChatMessage.sender.in_(("visitor", "ai", "agent")))
        .order_by(ChatMessage.id.desc())
        .limit(limit + 1)
    ).all()
    rows = list(reversed(rows))[:-1]  # the newest is the question being answered now
    return [("customer" if m.sender == "visitor" else "assistant", m.text) for m in rows]


def seen(db: Session, chat: Chat) -> None:
    chat.visitor_seen_at = _now()
    db.commit()


def _names(db: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return {u.id: (u.name or u.email.split("@")[0]) for u in db.scalars(select(User).where(User.id.in_(ids)))}


def messages(db: Session, chat: Chat, after: int = 0, for_visitor: bool = False) -> list[dict]:
    q = select(ChatMessage).where(ChatMessage.chat_id == chat.id, ChatMessage.id > after).order_by(ChatMessage.id)
    rows = db.scalars(q.limit(200)).all()
    names = _names(db, {m.author_id for m in rows if m.author_id})
    from app.services import files

    attached = files.infos(db, {m.file_id for m in rows if m.file_id})
    out = []
    for m in rows:
        if for_visitor and m.sender == "visitor":
            continue  # the widget already shows what the visitor typed
        name = names.get(m.author_id, "Team") if m.sender == "agent" else ""
        item = {"id": m.id, "sender": m.sender, "name": name, "text": m.text, "at": m.created_at.isoformat()}
        if m.file_id in attached:
            item["file"] = attached[m.file_id]
        out.append(item)
    return out


TYPING_SECONDS = 6  # "is typing…" shows for this long after the last keystroke ping


def is_online(chat: Chat) -> bool:
    """The customer can be answered live: on the website right now, or (messaging apps) within the
    24 hours Meta allows after their last message."""
    if chat.status == "closed":
        return False
    limit = APP_WINDOW_SECONDS if (chat.channel or "web") != "web" else ONLINE_SECONDS
    return (_now() - _aware(chat.visitor_seen_at)).total_seconds() < limit


def _recent(d: datetime | None, seconds: int = TYPING_SECONDS) -> bool:
    return bool(d and (_now() - _aware(d)).total_seconds() < seconds)


def visitor_state(db: Session, chat: Chat, after: int, with_own: bool = False) -> dict:
    agent = _names(db, {chat.agent_id}).get(chat.agent_id, "") if chat.agent_id else ""
    return {
        "status": chat.status,
        "agent": agent if chat.status == "human" else "",
        "agent_typing": chat.status == "human" and _recent(chat.agent_typing_at),
        # After a person from the team helped, the customer can rate the chat once.
        "can_rate": chat.status == "closed" and bool(chat.last_agent_id) and chat.rating is None,
        "messages": messages(db, chat, after, for_visitor=not with_own),
    }


def _previous_chats(db: Session, chat: Chat) -> int:
    """How many earlier chats came from the same browser (0 = first visit)."""
    if not chat.visitor_id:
        return 0
    return (
        db.scalar(
            select(func.count(Chat.id)).where(
                Chat.org_id == chat.org_id, Chat.visitor_id == chat.visitor_id, Chat.id < chat.id
            )
        )
        or 0
    )


def device_of(user_agent: str) -> str:
    """'iPhone · Safari' from a browser's User-Agent. Rough on purpose: it's a hint for the team."""
    ua = user_agent or ""
    system = next(
        (
            n
            for k, n in (
                ("iPhone", "iPhone"),
                ("iPad", "iPad"),
                ("Android", "Android"),
                ("Windows", "Windows"),
                ("Macintosh", "Mac"),
                ("CrOS", "Chromebook"),
                ("Linux", "Linux"),
            )
            if k in ua
        ),
        "",
    )
    browser = next(
        (
            n
            for k, n in (
                ("Edg/", "Edge"),
                ("OPR/", "Opera"),
                ("SamsungBrowser", "Samsung Internet"),
                ("Firefox/", "Firefox"),
                ("CriOS", "Chrome"),
                ("Chrome/", "Chrome"),
                ("Safari/", "Safari"),
            )
            if k in ua
        ),
        "",
    )
    return " · ".join(x for x in (system, browser) if x)[:80]


def note_visitor(
    db: Session, chat: Chat, visitor_id: str = "", tz: str = "", user_agent: str = "", page: str = ""
) -> None:
    """Remember who and where the visitor is: same browser (returning visitor), device, time zone, current page."""
    import re as _re

    changed = False
    vid = _re.sub(r"[^A-Za-z0-9_-]", "", visitor_id or "")[:40]
    if vid and not chat.visitor_id:
        chat.visitor_id, changed = vid, True
    if tz and not chat.timezone and _re.fullmatch(r"[A-Za-z_]+(/[A-Za-z0-9_+-]+){0,2}", tz):
        chat.timezone, changed = tz[:60], True
    if user_agent and not chat.device:
        chat.device, changed = device_of(user_agent), True
    if page and page[:300] != chat.current_page:
        chat.current_page, changed = page[:300], True
    if changed:
        db.commit()


def visitor_typing(db: Session, chat: Chat) -> None:
    if chat.status == "human" and not _recent(chat.visitor_typing_at, 2):
        chat.visitor_typing_at = _now()
        db.commit()


def agent_typing(db: Session, chat: Chat, user: User) -> None:
    if chat.status != "human" or chat.agent_id != user.id:
        raise ChatError("Join the chat first.")
    if not _recent(chat.agent_typing_at, 2):
        chat.agent_typing_at = _now()
        db.commit()


def rate(db: Session, chat: Chat, rating: int, comment: str = "") -> None:
    """The customer's thumbs up or down after a chat with a person. Once per chat."""
    if chat.status != "closed" or not chat.last_agent_id:
        raise ChatError("You can rate the chat once it has ended.")
    if chat.rating is not None:
        raise ChatError("Thanks, you already rated this chat.")
    chat.rating, chat.rating_comment = (1 if rating > 0 else -1), " ".join((comment or "").split())[:500]
    chat.rated_at, chat.rated_agent_id = _now(), chat.last_agent_id
    db.commit()


# ---------------- Team side ----------------
def get(db: Session, org: Organization, chat_id: int) -> Chat:
    chat = db.get(Chat, chat_id)
    if not chat or chat.org_id != org.id:
        raise LookupError
    return chat


def _system(db: Session, chat: Chat, text: str) -> None:
    add(db, chat, "system", text)


def _who(user: User) -> str:
    return user.name or user.email.split("@")[0]


def join(db: Session, chat: Chat, user: User) -> Chat:
    if chat.status == "closed":
        raise ChatError("This chat has ended.")
    if chat.status == "human" and chat.agent_id and chat.agent_id != user.id:
        other = _names(db, {chat.agent_id}).get(chat.agent_id, "someone else")
        raise ChatError(f"{other} is already in this chat.")
    if chat.status == "human" and chat.agent_id == user.id:
        return chat
    chat.status, chat.agent_id, chat.last_agent_id = "human", user.id, user.id
    _system(db, chat, f"{_who(user)} from the team joined the chat.")
    _claim_tickets(db, chat, user)
    return chat


def _open_tickets(db: Session, chat: Chat) -> list:
    from app.db.models import Ticket

    return db.scalars(select(Ticket).where(Ticket.chat_id == chat.id, Ticket.status == "handoff")).all()


def _responded(db: Session, chat: Chat) -> None:
    from app.services import tickets

    for t in _open_tickets(db, chat):
        tickets.responded(t)
    db.commit()


def last_message(db: Session, chat: Chat) -> ChatMessage | None:
    """The newest message from the customer or the team (not AskOwl's system notes)."""
    return db.scalars(
        select(ChatMessage)
        .where(ChatMessage.chat_id == chat.id, ChatMessage.sender.in_(("visitor", "agent", "ai")))
        .order_by(ChatMessage.id.desc())
        .limit(1)
    ).first()


def _claim_tickets(db: Session, chat: Chat, user: User) -> None:
    """Joining a chat takes its open questions, so the Inbox shows who is handling the customer."""
    from app.services import tickets

    db.flush()
    for t in _open_tickets(db, chat):
        if not t.assigned_to_id:
            tickets.assign(db, user, t, user.id)
        tickets.responded(t)  # the customer sees "Sam joined the chat"
    db.commit()


def reply(db: Session, chat: Chat, user: User, text: str) -> dict:
    if chat.status != "human" or chat.agent_id != user.id:
        raise ChatError("Join the chat before replying.")
    if not text.strip():
        raise ChatError("Type a message first.")
    m = add(db, chat, "agent", text, author=user)
    _responded(db, chat)
    from app.db.models import Ticket
    from app.services import learn

    asked = db.scalar(select(Ticket).where(Ticket.chat_id == chat.id, Ticket.status.in_(("handoff", "closed")),
                                           Ticket.channel != "playground").order_by(Ticket.id.desc()))  # fmt: skip
    if asked is not None:
        learn.offer(db, asked, text, user)  # the team answered what AskOwl passed on
    return messages(db, chat, m.id - 1)[0]


def send_file(db: Session, chat: Chat, user: User, data: bytes, name: str, caption: str = "") -> dict:
    """The person in the chat sends a photo or PDF."""
    from app.services import files

    if chat.status != "human" or chat.agent_id != user.id:
        raise ChatError("Join the chat before sending a file.")
    try:
        f = files.save(db, chat, data, name)
    except files.FileError as e:
        raise ChatError(str(e)) from e
    m = add(db, chat, "agent", caption.strip() or files.label(f), author=user, file_id=f.id)
    _responded(db, chat)
    return messages(db, chat, m.id - 1)[0]


def visitor_file(db: Session, chat: Chat, data: bytes, name: str, caption: str = "") -> dict:
    """The customer sends a photo or PDF. AskOwl can't look at it, so while nobody from the team is in
    the chat it's passed to them (the chat goes to the top of the Inbox)."""
    from app.services import files, i18n

    if chat.status == "closed":
        raise ChatError("This chat has ended.")
    try:
        f = files.save(db, chat, data, name)
    except files.FileError as e:
        raise ChatError(str(e)) from e
    m = add(db, chat, "visitor", caption.strip() or files.label(f), file_id=f.id)
    out: dict = {"message_id": m.id, "file": files.info(f), "answer": None}
    if chat.status in ("ai", "waiting"):
        if chat.status == "ai":
            chat.status = "waiting"
            db.commit()
        reply = i18n.say(chat.lang or "en", "file_received")
        out["answer"] = reply
        out["reply_id"] = add(db, chat, "ai", reply).id
    return out


def release(db: Session, chat: Chat, user: User) -> Chat:
    if chat.status != "human":
        raise ChatError("Nobody from the team is in this chat.")
    chat.status, chat.agent_id = "ai", None
    _system(db, chat, f"{_who(user)} handed the chat back to the AI assistant.")
    return chat


def end(db: Session, chat: Chat, user: User) -> Chat:
    if chat.status == "closed":
        return chat
    chat.status, chat.agent_id = "closed", None
    _system(db, chat, "The chat has ended. Thanks for getting in touch!")
    from app.services import tickets

    db.flush()
    for t in _open_tickets(db, chat):  # ending the chat finishes the questions it handed to the team
        tickets.set_status(db, user, t, "closed", "Chat ended.")
    db.commit()
    if chat.last_agent_id:  # a person helped: email the customer the conversation, if we have their address
        from app.services import notifications

        notifications.dispatch_transcript(chat.id)
    return chat


def to_dict(db: Session, chat: Chat, names: dict[int, str] | None = None) -> dict:
    names = names if names is not None else _names(db, {chat.agent_id} if chat.agent_id else set())
    last = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.chat_id == chat.id, ChatMessage.sender != "system")
        .order_by(ChatMessage.id.desc())
        .limit(1)
    ).first()
    first_q = db.scalars(
        select(ChatMessage.text)
        .where(ChatMessage.chat_id == chat.id, ChatMessage.sender == "visitor")
        .order_by(ChatMessage.id)
        .limit(1)
    ).first()
    online = is_online(chat)
    return {
        "id": chat.id,
        "status": chat.status,
        "lang": chat.lang or "en",
        "agent": {"id": chat.agent_id, "name": names.get(chat.agent_id, "")} if chat.agent_id else None,
        "visitor_name": chat.visitor_name,
        "visitor_contact": chat.visitor_contact,
        "page": chat.page,
        "online": online,
        "first_question": (first_q or "")[:200],
        "last_message": {"sender": last.sender, "text": last.text[:160]} if last else None,
        "created_at": chat.created_at.isoformat(),
        "last_message_at": chat.last_message_at.isoformat(),
        "visitor_typing": chat.status == "human" and _recent(chat.visitor_typing_at),
        "device": chat.device,
        "channel": chat.channel or "web",
        "timezone": chat.timezone,
        "current_page": chat.current_page or chat.page,
        "previous_chats": _previous_chats(db, chat),
        "rating": {"value": chat.rating, "comment": chat.rating_comment} if chat.rating is not None else None,
    }


def list_for(db: Session, org: Organization) -> list[dict]:
    since = _now() - timedelta(hours=LIST_HOURS)
    rows = db.scalars(
        select(Chat)
        .where(Chat.org_id == org.id, Chat.last_message_at >= since)
        .order_by(Chat.last_message_at.desc())
        .limit(100)
    ).all()
    names = _names(db, {c.agent_id for c in rows if c.agent_id})
    order = {"waiting": 0, "human": 1, "ai": 2, "closed": 3}
    out = [to_dict(db, c, names) for c in rows]
    # People who are waiting first, then chats with a person in them, then the rest; newest first within each.
    return sorted(out, key=lambda c: (order.get(c["status"], 9), not c["online"]))
