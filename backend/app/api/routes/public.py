"""Public endpoints used by the chat widget on a business's own website. No login needed."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.core.ratelimit import Limiter, client_ip
from app.db.models import Chat, Organization, Service
from app.db.session import get_db
from app.schemas import AskRequest, BookIn, ContactIn
from app.services import booking, chats, intake, rag, tickets

router = APIRouter(prefix="/api/public", tags=["public widget"])

widget_limit = Limiter(config.PUBLIC_RATE_LIMIT, 60)  # questions per visitor per minute
poll_limit = Limiter(150, 60)  # the open chat checks for team replies every few seconds


def _rate_limit(request: Request) -> None:
    if not widget_limit.allow(client_ip(request)):
        raise HTTPException(429, "Too many questions. Please wait a minute.")


def _org(db: Session, slug: str) -> Organization:
    org = db.scalar(select(Organization).where(Organization.slug == slug))
    if not org:
        raise HTTPException(404, "Unknown business.")
    return org


@router.get("/calendar/{token}.ics")
def calendar_feed(token: str, db: Session = Depends(get_db)):
    """Private calendar feed for Google Calendar, Apple Calendar or Outlook ("subscribe by URL")."""
    org = booking.find_by_calendar_token(db, token)
    if not org:
        raise HTTPException(404, "Calendar not found.")
    return Response(
        booking.ics(db, org),
        media_type="text/calendar; charset=utf-8",
        headers={"Cache-Control": "no-cache", "Content-Disposition": 'inline; filename="bookings.ics"'},
    )


@router.get("/{slug}/config")
def widget_config(slug: str, db: Session = Depends(get_db)):
    org = _org(db, slug)
    return {
        "name": org.name,
        "color": org.widget_color,
        "greeting": org.greeting or f"Hi! I'm the {org.name} assistant. How can I help?",
        "booking": booking.is_open(db, org),
        "intake": [
            {k: q.get(k) for k in ("id", "label", "kind", "required", "options") if k in q}
            for q in intake.questions(org, "web")
        ],
    }


@router.get("/{slug}/booking")
def booking_options(slug: str, db: Session = Depends(get_db)):
    org = _org(db, slug)
    if not booking.is_open(db, org):
        return {"enabled": False, "services": []}
    return {
        "enabled": True,
        "timezone": org.timezone,
        "today": booking.today(org).isoformat(),
        "services": [booking.service_dict(s) for s in booking.services(db, org, active_only=True)],
    }


@router.get("/{slug}/slots")
def booking_slots(
    slug: str,
    service_id: int,
    request: Request,
    start: date | None = None,
    days: int = 7,
    db: Session = Depends(get_db),
):
    _rate_limit(request)
    org = _org(db, slug)
    s = db.get(Service, service_id)
    if not booking.is_open(db, org) or not s or s.org_id != org.id or not s.active:
        raise HTTPException(404, "Booking isn't available.")
    first = max(start or booking.today(org), booking.today(org))
    return booking.availability(db, org, s, first, max(1, min(days, 14)))


@router.post("/{slug}/appointments", status_code=201)
def book_online(slug: str, body: BookIn, request: Request, db: Session = Depends(get_db)):
    _rate_limit(request)
    org = _org(db, slug)
    if not booking.is_open(db, org):
        raise HTTPException(404, "Booking isn't available.")
    try:
        a = booking.book(db, org, body.service_id, body.start, body.name, body.contact, body.note, channel="web")
    except booking.BookingError as e:
        raise HTTPException(400, str(e)) from e
    return {
        "id": a.id,
        "service": a.service_name,
        "when": booking.when_text(a, org),
        "timezone": org.timezone,
        "emailed": booking.is_email(a.customer_contact),
    }


@router.post("/{slug}/ask")
def public_ask(slug: str, body: AskRequest, request: Request, db: Session = Depends(get_db)):
    _rate_limit(request)
    org = _org(db, slug)
    chat = chats.for_visitor(db, org, body.chat_id, request.headers.get("x-chat-key", ""))
    out: dict = {}
    if not chat:  # first question (or the last chat was ended): start a conversation
        chat, key = chats.start(db, org, body.page)
        out["chat_key"] = key
    out["chat_id"] = chat.id
    try:
        chats.add(db, chat, "visitor", body.question)
        if chat.status == "human":
            # Someone from the team is in the chat: AskOwl stays quiet and the message goes to them.
            return out | {"answer": None, "handoff": False, "human": True}
        if booking.wants_booking(body.question) and booking.is_open(db, org):
            # Booking requests open the booking form in the chat instead of searching the documents.
            text = "Sure, let's find you a time. Pick a service below."
            m = chats.add(db, chat, "ai", text)
            return out | {"answer": text, "handoff": False, "booking": True, "message_id": m.id}
        answer = rag.answer(db, org, body.question)
        ticket = tickets.create(db, org, answer, channel="web", chat_id=chat.id)
        m = chats.add(db, chat, "ai", answer.answer, ticket_id=ticket.id)
    except chats.ChatError as e:
        raise HTTPException(400, str(e)) from e
    if answer.handoff and chat.status == "ai":
        chat.status = "waiting"  # shows at the top of the team's Live chats
        db.commit()
    out |= {"answer": answer.answer, "handoff": answer.handoff, "ticket_id": ticket.id, "message_id": m.id}
    if answer.handoff:
        out["contact_key"] = tickets.contact_key(ticket.id)  # lets this visitor leave an email or phone
    return out


@router.get("/{slug}/chats/{chat_id}")
def chat_updates(
    slug: str, chat_id: int, request: Request, after: int = 0, history: bool = False, db: Session = Depends(get_db)
):
    """The widget checks here every few seconds for replies from the team. Needs the chat's X-Chat-Key."""
    if not poll_limit.allow(client_ip(request)):
        raise HTTPException(429, "Too many requests.")
    org = _org(db, slug)
    try:
        chat = chats.visitor_chat(db, org, chat_id, request.headers.get("x-chat-key", ""))
    except LookupError as e:
        raise HTTPException(404, "Chat not found.") from e
    chats.seen(db, chat)
    return chats.visitor_state(db, chat, after, with_own=history)  # history: reopening the page shows everything


@router.post("/{slug}/tickets/{ticket_id}/contact")
def leave_contact(slug: str, ticket_id: int, body: ContactIn, request: Request, db: Session = Depends(get_db)):
    """A website visitor whose question went to the team leaves an email or phone number."""
    _rate_limit(request)
    org = _org(db, slug)
    try:
        t = tickets.add_contact(db, org, ticket_id, body.key, body.name, body.contact, body.answers)
    except LookupError as e:
        raise HTTPException(404, "Ticket not found.") from e
    except tickets.TicketError as e:
        raise HTTPException(400, str(e)) from e
    if t.chat_id and (chat := db.get(Chat, t.chat_id)):
        chat.visitor_name, chat.visitor_contact = t.contact_name, t.contact
        db.commit()
    return {"ok": True, "contact": t.contact}
