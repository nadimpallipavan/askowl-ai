"""The Inbox: one place where the team handles every customer who needs a person.

A conversation is either one website chat (with all the questions it handed to the team) or one ticket that
came without a chat (a phone call, an API question). For each one the Inbox works out the next step, so nobody
has to think about which page to use:
  join   the customer is on the website right now: join the chat and talk live
  email  they left an email address: reply by email
  call   they left a phone number or called: call them back
  none   there is no way to reach them: just mark it done

"Try it" questions from the dashboard are tests and never appear here (they stay in History).
Whoever joins, replies or calls takes the conversation, so two people never answer the same customer.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Chat, Organization, Ticket, User
from app.services import chats, notifications, tickets

DONE_DAYS = 30
VIEWS = ("needs", "mine", "live", "done")


class InboxError(Exception):
    """The message is safe to show."""


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def ref_of(t: Ticket) -> str:
    return f"chat:{t.chat_id}" if t.chat_id else f"ticket:{t.id}"


def _online(chat: Chat | None) -> bool:
    return bool(chat) and chats.is_online(chat)


def _visitor_name(chat: Chat) -> str:
    app = {"whatsapp": "WhatsApp", "messenger": "Messenger", "instagram": "Instagram"}.get(chat.channel or "")
    return f"{app} customer #{chat.id}" if app else f"Website visitor #{chat.id}"


def _phone(s: str) -> str:
    digits = "".join(ch for ch in (s or "") if ch.isdigit() or ch == "+")
    return digits if len(digits.replace("+", "")) >= 7 else ""


def lateness(org: Organization | None, rows: list[Ticket], chat: Chat | None, last, online: bool, is_open: bool):
    """Is the team late with this customer? Returns {"kind", "minutes", "since"} or None.
      customer_waiting  someone is in the chat but the customer's last message has no answer
      no_reply          it was given to someone who hasn't joined, written, emailed or called
      nobody_free       nobody could take it and the customer is still waiting
    The deadline is shorter while the customer is on the website than after they left."""
    if not org or not is_open:
        return None
    limit = (org.reply_minutes_live if online else org.reply_minutes_later) or 5
    now = _now()

    def mins(d) -> float:
        return (now - _aware(d)).total_seconds() / 60

    open_rows = [t for t in rows if t.status == "handoff"]
    if chat and chat.status == "human":
        if last is not None and last.sender == "visitor" and mins(last.created_at) > limit:
            return {"kind": "customer_waiting", "minutes": int(mins(last.created_at)), "since": _aware(last.created_at)}
        return None
    if not open_rows:
        return None
    assigned = [t for t in open_rows if t.assigned_to_id]
    if assigned:
        if any(t.first_reply_at for t in assigned):
            return None
        start = min(_aware(t.assigned_at or t.created_at) for t in assigned)
        if mins(start) > limit:
            return {"kind": "no_reply", "minutes": int(mins(start)), "since": start}
        return None
    start = min(_aware(t.created_at) for t in open_rows)
    if mins(start) > limit:
        return {"kind": "nobody_free", "minutes": int(mins(start)), "since": start}
    return None


def _item(
    ref: str, rows: list[Ticket], chat: Chat | None, names: dict[int, str], org: Organization | None = None, last=None
) -> dict:
    rows = sorted(rows, key=lambda t: t.id)
    open_rows = [t for t in rows if t.status == "handoff"]
    latest = rows[-1] if rows else None
    contact = next((t.contact for t in reversed(rows) if t.contact), "") or (chat.visitor_contact if chat else "")
    name = next((t.contact_name for t in reversed(rows) if t.contact_name), "") or (chat.visitor_name if chat else "")
    caller = next((t.caller for t in reversed(rows) if t.caller), "")
    channel = latest.channel if latest else "web"
    if chat and (chat.channel or "web") != "web":
        channel = chat.channel  # whatsapp | messenger | instagram
    online = _online(chat)
    email = contact if notifications.is_email(contact) else ""
    phone = _phone(contact) if not email else ""
    phone = phone or _phone(caller)

    if chat and chat.status == "human" and chat.agent_id:
        handler = {"id": chat.agent_id, "name": names.get(chat.agent_id, "")}
    else:
        who = next((t.assigned_to_id for t in reversed(open_rows or rows) if t.assigned_to_id), None)
        handler = {"id": who, "name": names.get(who, "")} if who else None

    active_chat = bool(chat and chat.status in ("waiting", "human"))
    is_open = bool(open_rows) or active_chat
    if online and chat and chat.status != "closed":
        step = "join"
    elif email:
        step = "email"
    elif phone:
        step = "call"
    else:
        step = "none"

    question = (open_rows[-1] if open_rows else latest).question if latest else ""
    since = min((t.created_at for t in open_rows), default=None) or (
        chat.last_message_at if chat else (latest.created_at if latest else _now())
    )
    named = bool(name)
    if not name:
        name = (
            "Caller " + caller
            if channel == "voice" and caller
            else (email or (_visitor_name(chat) if chat else f"Customer #{latest.id}"))
        )
    late = lateness(org, rows, chat, last, online, is_open)
    tags: list[str] = []
    for t in rows:
        for tag in (t.tags or "").split(","):
            if tag and tag not in tags:
                tags.append(tag)
    from app.services.contacts import key_of

    return {
        "ref": ref,
        "tags": tags,
        "contact_key": key_of(email or phone),  # opens their profile in Contacts
        "late": {"kind": late["kind"], "minutes": late["minutes"]} if late else None,
        "chat_id": chat.id if chat else None,
        "ticket_id": latest.id if latest else None,
        "ticket_ids": [t.id for t in open_rows],
        "channel": channel,
        "name": name,
        "email": email,
        "phone": phone,
        "phone_display": (contact if _phone(contact) and not email else caller) if phone else "",
        "named": named,
        "online": online,
        "chat_status": chat.status if chat else None,
        "question": question,
        "questions": len(open_rows) or len(rows),
        "since": _aware(since).isoformat(),
        "last_at": _aware(
            max([t.created_at for t in rows] + ([chat.last_message_at] if chat else []), default=since)
        ).isoformat(),
        "handler": handler,
        "status": "open" if is_open else "done",
        "next": step,
        "lang": (chat.lang if chat else None) or (latest.lang if latest else "en") or "en",
        "after_hours": any(t.after_hours for t in open_rows),
        "call_id": latest.call_id if latest and latest.channel == "voice" else "",
    }


def _names(db: Session, ids: set) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {u.id: (u.name or u.email) for u in db.scalars(select(User).where(User.id.in_(ids)))}


def _group(db: Session, org: Organization, rows: list[Ticket], extra_chats: list[Chat]) -> list[dict]:
    groups: dict[str, list[Ticket]] = {}
    for t in rows:
        groups.setdefault(ref_of(t), []).append(t)
    chat_ids = {t.chat_id for t in rows if t.chat_id} | {c.id for c in extra_chats}
    chat_map = {c.id: c for c in extra_chats}
    missing = chat_ids - set(chat_map)
    if missing:
        chat_map |= {c.id: c for c in db.scalars(select(Chat).where(Chat.id.in_(missing), Chat.org_id == org.id))}
    for c in extra_chats:
        groups.setdefault(f"chat:{c.id}", [])
    names = _names(db, {t.assigned_to_id for t in rows} | {c.agent_id for c in chat_map.values() if c.agent_id})
    out = []
    for ref, items in groups.items():
        chat = chat_map.get(int(ref.split(":")[1])) if ref.startswith("chat:") else None
        last = chats.last_message(db, chat) if chat and chat.status == "human" else None
        out.append(_item(ref, items, chat, names, org, last))
    return out


def _open_rows(db: Session, org: Organization) -> list[Ticket]:
    return db.scalars(
        select(Ticket)
        .where(Ticket.org_id == org.id, Ticket.status == "handoff", Ticket.channel != "playground")
        .order_by(Ticket.id.desc())
        .limit(500)
    ).all()


def _active_chats(db: Session, org: Organization, online_only: bool = False) -> list[Chat]:
    since = _now() - timedelta(hours=chats.LIST_HOURS)
    q = select(Chat).where(Chat.org_id == org.id, Chat.last_message_at >= since)
    if online_only:
        q = q.where(Chat.status != "closed", Chat.visitor_seen_at >= _now() - timedelta(seconds=chats.ONLINE_SECONDS))
    else:
        q = q.where(Chat.status.in_(("waiting", "human")))
    return db.scalars(q.limit(200)).all()


def list_for(db: Session, org: Organization, user: User | None, view: str = "needs", tag: str = "") -> list[dict]:
    items = _list(db, org, user, view)
    return [i for i in items if tag in i["tags"]] if tag else items


def _list(db: Session, org: Organization, user: User | None, view: str = "needs") -> list[dict]:
    if view not in VIEWS:
        view = "needs"
    if view == "done":
        since = _now() - timedelta(days=DONE_DAYS)
        closed = db.scalars(
            select(Ticket)
            .where(
                Ticket.org_id == org.id,
                Ticket.status == "closed",
                Ticket.channel != "playground",
                Ticket.created_at >= since,
            )
            .order_by(Ticket.id.desc())
            .limit(300)
        ).all()
        still_open = {ref_of(t) for t in _open_rows(db, org)}
        items = [i for i in _group(db, org, closed, []) if i["ref"] not in still_open and i["status"] == "done"]
        return sorted(items, key=lambda i: i["last_at"], reverse=True)[:100]

    if view == "live":
        live = _active_chats(db, org, online_only=True)
        rows = []
        if live:
            rows = db.scalars(
                select(Ticket).where(Ticket.chat_id.in_([c.id for c in live]), Ticket.status == "handoff")
            ).all()
        items = _group(db, org, rows, live)
        return sorted(items, key=lambda i: i["last_at"], reverse=True)

    items = [i for i in _group(db, org, _open_rows(db, org), _active_chats(db, org)) if i["status"] == "open"]
    if view == "mine":
        items = [i for i in items if user and i["handler"] and i["handler"]["id"] == user.id]
    # Late ones first, then customers on the website right now, then whoever has waited longest.
    return sorted(items, key=lambda i: (not i["late"], not i["online"], i["since"]))


def counts(db: Session, org: Organization, user: User) -> dict:
    """Small numbers for the menu badge: open conversations, mine, and how many are late."""
    items = list_for(db, org, user, "needs")
    return {
        "open": len(items),
        "mine": sum(1 for i in items if i["handler"] and i["handler"]["id"] == user.id),
        "late": sum(1 for i in items if i["late"]),
    }


# ---------------- One conversation ----------------
def _load(db: Session, org: Organization, ref: str) -> tuple[list[Ticket], Chat | None]:
    kind, _, raw = (ref or "").partition(":")
    if not raw.isdigit() or kind not in ("chat", "ticket"):
        raise LookupError
    if kind == "chat":
        chat = db.get(Chat, int(raw))
        if not chat or chat.org_id != org.id:
            raise LookupError
        rows = db.scalars(
            select(Ticket)
            .where(Ticket.chat_id == chat.id, Ticket.status.in_(("handoff", "closed")))
            .order_by(Ticket.id)
        ).all()
        return list(rows), chat
    t = db.get(Ticket, int(raw))
    if not t or t.org_id != org.id or t.channel == "playground":
        raise LookupError
    return [t], None


def detail(db: Session, org: Organization, ref: str) -> dict:
    from app.services import email

    rows, chat = _load(db, org, ref)
    names = _names(db, {t.assigned_to_id for t in rows} | ({chat.agent_id} if chat else set()))
    last = chats.last_message(db, chat) if chat and chat.status == "human" else None
    item = _item(ref, rows, chat, names, org, last)
    return item | {
        "tickets": [tickets.detail(db, t) for t in rows],
        "chat": chats.to_dict(db, chat) | {"messages": chats.messages(db, chat)} if chat else None,
        "email_on": email.enabled(),
    }


def _open_tickets(rows: list[Ticket]) -> list[Ticket]:
    return [t for t in rows if t.status == "handoff"]


def assign(db: Session, org: Organization, actor: User, ref: str, user_id: int | None) -> None:
    rows, _chat = _load(db, org, ref)
    targets = _open_tickets(rows) or rows[-1:]
    if not targets:
        raise InboxError("There's nothing to assign in this conversation yet.")
    for t in targets:
        tickets.assign(db, actor, t, user_id)


def claim(db: Session, actor: User, rows: list[Ticket]) -> None:
    """Whoever acts on a conversation takes it, unless someone else already has it."""
    for t in _open_tickets(rows):
        if not t.assigned_to_id:
            tickets.assign(db, actor, t, actor.id)


def done(db: Session, org: Organization, actor: User, ref: str, note: str = "", notify: bool = False) -> None:
    rows, chat = _load(db, org, ref)
    open_rows = _open_tickets(rows)
    if notify:
        target = next((t for t in reversed(rows) if notifications.is_email(t.contact)), None)
        if target is None:
            raise InboxError("This customer didn't leave an email address, so you can't email them.")
        if target.status != "handoff":  # the email goes with closing, so reopen the one we email about
            target.status = "handoff"
            open_rows.append(target)
        open_rows = [target] + [t for t in open_rows if t.id != target.id]
    for i, t in enumerate(open_rows):
        tickets.set_status(db, actor, t, "closed", note if i == 0 else "", notify_customer=notify and i == 0)
    if chat and chat.status == "human":
        chats.end(db, chat, actor)
    elif chat and chat.status == "waiting":
        chat.status = "ai"  # nobody needs to join any more; AskOwl keeps answering if they ask again
    db.commit()
    from app.services import routing

    routing.drain(db, org)  # someone just freed up: give them the next waiting customer


def reopen(db: Session, org: Organization, actor: User, ref: str) -> None:
    rows, _chat = _load(db, org, ref)
    if not rows:
        raise InboxError("There's nothing to reopen.")
    tickets.set_status(db, actor, rows[-1], "handoff")


def email_reply(db: Session, org: Organization, actor: User, ref: str, body: str, close: bool = False) -> None:
    rows, chat = _load(db, org, ref)
    target = next((t for t in reversed(rows) if notifications.is_email(t.contact)), None)
    if target is None and chat and notifications.is_email(chat.visitor_contact) and rows:
        target = rows[-1]
        target.contact, target.contact_name = chat.visitor_contact, target.contact_name or chat.visitor_name
    if target is None:
        raise InboxError("This customer didn't leave an email address, so you can't email them.")
    claim(db, actor, rows)
    tickets.reply(db, actor, target, body)
    if close:
        done(db, org, actor, ref)


def note(db: Session, org: Organization, actor: User, ref: str, body: str) -> None:
    rows, _chat = _load(db, org, ref)
    if not rows:
        raise InboxError("Notes can be added once the customer has asked for a person.")
    tickets.add_note(db, actor, rows[-1], body)


def called_back(db: Session, org: Organization, actor: User, ref: str, outcome: str = "") -> None:
    rows, _chat = _load(db, org, ref)
    claim(db, actor, rows)
    done(db, org, actor, ref, ("Called back. " + outcome.strip()).strip())


def suggest(db: Session, org: Organization, ref: str) -> dict:
    """A draft answer for the team, written from the business's own documents. Nothing is sent."""
    from app.services import llm, rag

    rows, chat = _load(db, org, ref)
    question, history, lang = "", None, "en"
    if chat:
        from app.db.models import ChatMessage

        last = db.scalars(
            select(ChatMessage)
            .where(ChatMessage.chat_id == chat.id, ChatMessage.sender == "visitor")
            .order_by(ChatMessage.id.desc())
            .limit(1)
        ).first()
        question, history, lang = (last.text if last else ""), chats.history(db, chat), chat.lang or "en"
    if not question and rows:
        question, lang = rows[-1].question, rows[-1].lang or "en"
    if not question.strip():
        raise InboxError("There's no customer question to answer yet.")
    with llm.for_business(org, db):
        a = rag.answer(db, org, question, lang, channel="chat", history=history, team=True)
    if a.handoff:
        return {"text": "", "note": "Your documents don't answer this one, so write your own reply.", "sources": []}
    return {
        "text": a.answer,
        "note": "Drafted from your documents. Check it, then send.",
        "sources": [s.get("source", "") for s in (a.sources or [])][:3],
    }


def set_tags(db: Session, org: Organization, actor: User, ref: str, tags: list[str]) -> None:
    """Labels for the whole conversation (all its questions), e.g. "billing", "complaint", "vip"."""
    from app.services.contacts import clean_tags

    rows, _chat = _load(db, org, ref)
    if not rows:
        raise InboxError("Tags can be added once the customer has asked for a person.")
    value = clean_tags(tags)
    for t in rows:
        t.tags = value[:200]
    db.commit()


def tags_in_use(db: Session, org: Organization) -> list[dict]:
    counts: dict[str, int] = {}
    for raw in db.scalars(select(Ticket.tags).where(Ticket.org_id == org.id, Ticket.tags != "")):
        for tag in raw.split(","):
            if tag:
                counts[tag] = counts.get(tag, 0) + 1
    return [{"tag": t, "count": n} for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))]


def search(db: Session, org: Organization, q: str) -> list[dict]:
    """Every conversation (open or done) whose words, name, email or phone match."""
    from sqlalchemy import or_

    from app.db.models import ChatMessage

    q = " ".join((q or "").split())[:100]
    if len(q) < 2:
        return []
    like = f"%{q}%"
    rows = db.scalars(
        select(Ticket)
        .where(
            Ticket.org_id == org.id,
            Ticket.channel != "playground",
            Ticket.status.in_(("handoff", "closed")),
            or_(
                Ticket.question.ilike(like),
                Ticket.answer.ilike(like),
                Ticket.contact.ilike(like),
                Ticket.contact_name.ilike(like),
                Ticket.caller.ilike(like),
                Ticket.tags.ilike(like),
            ),
        )
        .order_by(Ticket.id.desc())
        .limit(200)
    ).all()
    chat_ids = set(
        db.scalars(
            select(ChatMessage.chat_id)
            .where(
                ChatMessage.org_id == org.id, ChatMessage.sender.in_(("visitor", "agent")), ChatMessage.text.ilike(like)
            )
            .limit(200)
        )
    )
    chat_ids |= set(
        db.scalars(
            select(Chat.id)
            .where(Chat.org_id == org.id, or_(Chat.visitor_name.ilike(like), Chat.visitor_contact.ilike(like)))
            .limit(200)
        )
    )
    refs = {ref_of(t) for t in rows} | {f"chat:{c}" for c in chat_ids}
    out = []
    for ref in refs:
        try:
            out.append(detail(db, org, ref))
        except LookupError:
            continue
    out = [
        {k: v for k, v in d.items() if k not in ("tickets", "chat")} for d in out if d["tickets"] or d["chat_status"]
    ]
    return sorted(out, key=lambda i: i["last_at"], reverse=True)[:50]
