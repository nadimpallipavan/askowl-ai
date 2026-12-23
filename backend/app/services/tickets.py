"""Tickets: every phone call, widget chat and playground question is logged per business.

Handed-off tickets can be assigned to a team member, get internal notes, and collect the website
visitor's contact details. Every change is kept in ticket_events, so the team sees who did what.
"""

import hashlib
import hmac
import json
import re
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Organization, Ticket, TicketEvent, User
from app.services import office
from app.services.rag import Answer


class TicketError(Exception):
    """A rule was broken; the message is safe to show."""


def create(
    db: Session, org: Organization, answer: Answer, channel: str, caller: str = "", call_id: str = "", chat_id=None
) -> Ticket:
    t = Ticket(
        chat_id=chat_id,
        org_id=org.id,
        channel=channel,
        caller=caller[:100],
        call_id=call_id[:100],
        question=answer.question,
        answer=answer.answer,
        confidence=answer.confidence,
        status="handoff" if answer.handoff else "ai_resolved",
        sources=json.dumps(answer.sources),
        lang=answer.lang,
        after_hours=office.is_closed(org),
        question_en=answer.question_en,
        answer_en=answer.answer_en,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    t.routed_to = None
    if t.status == "handoff" and channel in ("web", "voice", "api", "whatsapp", "messenger", "instagram"):
        from app.services import routing

        t.routed_to = routing.route(db, org, t)  # give the customer to someone free, or queue them
    if t.status == "handoff" and channel in ("web", "voice", "whatsapp", "messenger", "instagram"):
        from app.services import notifications

        notifications.dispatch(t.id)  # email the assigned person (or the whole team) in the background
        _webhook(db, t, "handoff.created", "created")
        from app.services import push

        push.handoff(db, t)
    return t


def _webhook(db: Session, t: Ticket, event: str, change: str, user: User | None = None) -> None:
    from app.services import webhooks

    by = (user.name or user.email) if user else ""
    webhooks.emit(db, t.org_id, event, webhooks.ticket_data(db, t, change, by))


def contact_key(ticket_id: int) -> str:
    """Secret code that lets the website visitor who asked add contact details to their own ticket."""
    return hmac.new(config.SECRET_KEY.encode(), f"ticket-contact:{ticket_id}".encode(), hashlib.sha256).hexdigest()[:32]


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _valid_contact(contact: str) -> bool:
    digits = re.sub(r"\D", "", contact)
    return bool(_EMAIL.match(contact)) or (
        7 <= len(digits) <= 15 and re.fullmatch(r"[+\d\s().-]+", contact) is not None
    )


def _event(db: Session, t: Ticket, kind: str, body: str = "", user: User | None = None) -> None:
    author = (user.name or user.email) if user else ""
    db.add(TicketEvent(ticket_id=t.id, user_id=user.id if user else None, author=author[:200], kind=kind, body=body))


def add_contact(
    db: Session, org: Organization, ticket_id: int, key: str, name: str, contact: str, answers: dict | None = None
) -> Ticket:
    t = db.get(Ticket, ticket_id)
    if not t or t.org_id != org.id or not hmac.compare_digest(key or "", contact_key(ticket_id)):
        raise LookupError
    contact, name = contact.strip()[:200], " ".join(name.split())[:100]
    if not _valid_contact(contact):
        raise TicketError("Please enter an email address or a phone number.")
    if t.channel not in ("web", "api"):
        raise TicketError("Contact details can only be added to website chats and API questions.")
    from app.services import intake

    try:
        given = intake.answers_for_web(org, answers or {})
    except intake.IntakeError as e:
        raise TicketError(str(e)) from e
    new_address = contact.lower() != (t.contact or "").strip().lower()
    t.contact_name, t.contact = name, contact
    if given:
        t.intake = json.dumps([{"q": x["q"], "a": x["a"]} for x in given])
    _event(db, t, "contact", f"{name} · {contact}" if name else contact)
    db.commit()
    _webhook(db, t, "handoff.updated", "contact")
    from app.services import notifications

    if new_address and t.status == "handoff" and notifications.is_email(contact):
        notifications.dispatch_customer_ack(t.id)  # "we got your question", in the background
    return t


def get(db: Session, org: Organization, ticket_id: int) -> Ticket:
    t = db.get(Ticket, ticket_id)
    if not t or t.org_id != org.id:
        raise LookupError
    return t


def assign(db: Session, actor: User | None, t: Ticket, user_id: int | None) -> Ticket:
    """actor None means AskOwl did it (automatic routing)."""
    member = None
    if user_id is not None:
        member = db.get(User, user_id)
        if not member or member.org_id != t.org_id:
            raise TicketError("That person isn't on your team.")
    if t.assigned_to_id == (member.id if member else None):
        return t
    t.assigned_to_id = member.id if member else None
    t.assigned_at = datetime.now(UTC) if member else None  # a new person gets a fresh reply deadline
    t.late_at = None
    _event(db, t, "assigned", (member.name or member.email) if member else "", actor)
    db.commit()
    _webhook(db, t, "handoff.updated", "assigned", actor)
    return t


def responded(t: Ticket) -> None:
    """The team answered this customer (joined the chat, wrote, emailed or called): the deadline is met."""
    if t.first_reply_at is None:
        t.first_reply_at = datetime.now(UTC)


def add_note(db: Session, actor: User, t: Ticket, body: str) -> Ticket:
    body = body.strip()
    if not body:
        raise TicketError("Write a note first.")
    _event(db, t, "note", body[:2000], actor)
    db.commit()
    return t


def _email_customer(db: Session, actor: User, t: Ticket, body: str = "", solved: bool = False) -> None:
    from app.services import email, notifications

    if not notifications.is_email(t.contact):
        raise TicketError("This customer didn't leave an email address, so you can't email them from here.")
    if not email.enabled():
        raise TicketError("Email isn't set up on this server yet, so nothing can be sent to the customer.")
    org = db.get(Organization, t.org_id)
    try:
        notifications.send_customer_reply(org, t, actor, body, solved=solved)
    except email.EmailError as e:
        raise TicketError(f"The email didn't go: {e}") from e


def set_status(
    db: Session, actor: User, t: Ticket, status: str, note: str = "", notify_customer: bool = False
) -> Ticket:
    changed = t.status != status
    if changed and status == "closed" and notify_customer:
        _email_customer(db, actor, t, solved=True)  # before closing, so a failed email leaves it open
        _event(db, t, "notified", "", actor)
    if changed:
        _event(db, t, "closed" if status == "closed" else "reopened", note.strip()[:2000], actor)
    elif note.strip():
        _event(db, t, "note", note.strip()[:2000], actor)
    t.status = status
    if note.strip():
        t.note = note.strip()[:2000]
    db.commit()
    if changed and status in ("closed", "handoff"):
        _webhook(db, t, "handoff.updated", "closed" if status == "closed" else "reopened", actor)
    return t


def reply(db: Session, actor: User, t: Ticket, body: str, close: bool = False) -> Ticket:
    """Email the team's answer to the customer, show it in their website chat if it's still open,
    keep it on the ticket's history, and optionally mark the ticket done."""
    body = body.strip()
    if not body:
        raise TicketError("Write your reply first.")
    _email_customer(db, actor, t, body[:5000])
    responded(t)
    if t.status == "handoff" and not t.assigned_to_id:
        assign(db, actor, t, actor.id)  # whoever replies takes the conversation
    _event(db, t, "reply", body[:5000], actor)
    from app.services import learn

    learn.offer(db, t, body, actor)  # offered to the owner: one click and AskOwl answers it next time
    if t.chat_id:
        from app.db.models import Chat
        from app.services import chats

        chat = db.get(Chat, t.chat_id)
        if chat and chat.org_id == t.org_id and chat.status != "closed":
            try:
                chats.add(db, chat, "agent", body[:5000], author=actor)
            except chats.ChatError:
                pass  # the chat is full; the email still went
    db.commit()
    _webhook(db, t, "handoff.updated", "replied", actor)
    if close and t.status != "closed":
        set_status(db, actor, t, "closed")
    return t


def detail(db: Session, t: Ticket) -> dict:
    events = db.scalars(select(TicketEvent).where(TicketEvent.ticket_id == t.id).order_by(TicketEvent.id)).all()
    from app.services import email

    return to_dict(t, db) | {
        "events": [
            {"kind": e.kind, "author": e.author, "body": e.body, "at": e.created_at.isoformat()} for e in events
        ],
        "email_on": email.enabled(),  # whether replies to the customer can be emailed from this server
    }


def to_dict(t: Ticket, db: Session | None = None, names: dict[int, str] | None = None) -> dict:
    assigned = None
    if t.assigned_to_id:
        if names is None and db is not None:
            u = db.get(User, t.assigned_to_id)
            names = {u.id: u.name or u.email} if u else {}
        assigned = {"id": t.assigned_to_id, "name": (names or {}).get(t.assigned_to_id, "")}
    return {
        "id": t.id,
        "created_at": t.created_at.isoformat(),
        "channel": t.channel,
        "caller": t.caller,
        "question": t.question,
        "answer": t.answer,
        "confidence": t.confidence,
        "status": t.status,
        "sources": json.loads(t.sources or "[]"),
        "note": t.note,
        "assigned_to": assigned,
        "contact_name": t.contact_name,
        "contact": t.contact,
        "chat_id": t.chat_id,
        "call_id": t.call_id,
        "intake": json.loads(t.intake or "[]"),
        "lang": t.lang or "en",
        "after_hours": bool(t.after_hours),
        "question_en": t.question_en,
        "answer_en": t.answer_en,
    }


def list_for(
    db: Session,
    org: Organization,
    status: str | None = None,
    limit: int = 100,
    assigned: str | None = None,
    me: User | None = None,
) -> list[dict]:
    q = select(Ticket).where(Ticket.org_id == org.id)
    if status:
        q = q.where(Ticket.status == status)
    if assigned == "me" and me:
        q = q.where(Ticket.assigned_to_id == me.id)
    elif assigned == "none":
        q = q.where(Ticket.assigned_to_id.is_(None))
    rows = db.scalars(q.order_by(Ticket.id.desc()).limit(limit)).all()
    names = {u.id: u.name or u.email for u in db.scalars(select(User).where(User.org_id == org.id))}
    return [to_dict(t, names=names) for t in rows]


def stats(db: Session, org: Organization) -> dict:
    rows = dict(
        db.execute(select(Ticket.status, func.count()).where(Ticket.org_id == org.id).group_by(Ticket.status)).all()
    )
    ai = rows.get("ai_resolved", 0)
    handoff = rows.get("handoff", 0)
    closed = rows.get("closed", 0)
    total = ai + handoff + closed
    return {
        "total": total,
        "ai_resolved": ai,
        "open_handoffs": handoff,
        "closed_by_staff": closed,
        "ai_resolution_rate": round(ai / total, 3) if total else 0.0,
    }
