"""Public endpoints used by the chat widget on a business's own website. No login needed."""

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.core.ratelimit import Limiter, client_ip
from app.db.models import Chat, Organization, Service
from app.db.session import get_db
from app.schemas import AskRequest, BookIn, ContactIn, RatingIn
from app.services import booking, chats, i18n, install, intake, language, office, plans, rag, tickets

router = APIRouter(prefix="/api/public", tags=["public widget"])

widget_limit = Limiter(config.PUBLIC_RATE_LIMIT, 60)  # questions per visitor per minute
poll_limit = Limiter(150, 60)  # the open chat checks for team replies every few seconds


def _rate_limit(request: Request) -> None:
    if not widget_limit.allow(client_ip(request)):
        raise HTTPException(429, "Too many questions. Please wait a minute.")


PAUSED = "This chat assistant isn't available right now. Please contact the business directly."


def languages(org: Organization) -> list[str]:
    return i18n.org_languages(org)


def _lang(org: Organization, requested: str | None) -> str:
    return requested if requested in languages(org) else "en"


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
def widget_config(request: Request, slug: str, lang: str | None = None, db: Session = Depends(get_db)):
    org = _org(db, slug)
    install.seen(db, org, request.headers.get("origin", ""), request.headers.get("referer", ""))
    lang = _lang(org, lang)
    return {
        "name": org.name,
        "color": org.widget_color,
        "lang": lang,
        "languages": languages(org),
        "greeting": i18n.business_text(org.greeting, lang)
        if org.greeting
        else i18n.t(lang, "chat_greeting", name=org.name),
        "booking": booking.is_open(db, org),
        "intake": [intake.localized(q, lang) for q in intake.questions(org, "web")],
        "office": {"open": not office.is_closed(org), "message": office.closed_message(org, lang)},
        "paused": not plans.answering(org),
    }


# ---------------- The customer's own "Change or cancel" page (link in their emails) ----------------
class RescheduleIn(BaseModel):
    start: datetime


def _manage(db: Session, appt_id: int, k: str, request: Request):
    _rate_limit(request)
    try:
        return booking.for_customer(db, appt_id, k)
    except LookupError as e:
        raise HTTPException(404, "This link doesn't work. Please check the email or call the business.") from e


def _manage_state(db: Session, appt, org) -> dict:
    lang = appt.lang or "en"
    return {
        "id": appt.id,
        "business": org.name,
        "slug": org.slug,
        "color": org.widget_color,
        "service": i18n.business_text(appt.service_name, lang),
        "service_id": appt.service_id,
        "when": booking.when_text(appt, org, lang),
        "start": appt.start_at.isoformat(),
        "timezone": org.timezone or "America/New_York",
        "status": appt.status,
        "name": appt.customer_name,
        "lang": lang,
        "can_change": booking.can_change(appt),
        "today": booking.today(org).isoformat(),
    }


@router.get("/manage/{appt_id}")
def manage_booking(appt_id: int, request: Request, k: str = "", db: Session = Depends(get_db)):
    appt, org = _manage(db, appt_id, k, request)
    return _manage_state(db, appt, org)


@router.post("/manage/{appt_id}/cancel")
def manage_cancel(appt_id: int, request: Request, k: str = "", db: Session = Depends(get_db)):
    appt, org = _manage(db, appt_id, k, request)
    try:
        booking.customer_cancel(db, appt, org)
    except booking.BookingError as e:
        raise HTTPException(400, i18n.error(appt.lang or "en", str(e))) from e
    return _manage_state(db, appt, org)


@router.post("/manage/{appt_id}/reschedule")
def manage_reschedule(appt_id: int, body: RescheduleIn, request: Request, k: str = "", db: Session = Depends(get_db)):
    appt, org = _manage(db, appt_id, k, request)
    try:
        booking.reschedule(db, appt, org, body.start)
    except booking.BookingError as e:
        raise HTTPException(400, i18n.error(appt.lang or "en", str(e))) from e
    return _manage_state(db, appt, org)


@router.get("/{slug}/booking")
def booking_options(slug: str, lang: str | None = None, db: Session = Depends(get_db)):
    org = _org(db, slug)
    lang = _lang(org, lang)
    if not booking.is_open(db, org):
        return {"enabled": False, "services": []}
    services = [booking.service_dict(s) for s in booking.services(db, org, active_only=True)]
    if lang != "en":
        for s in services:
            s["name"] = i18n.business_text(s["name"], lang)
            if s.get("description"):
                s["description"] = i18n.business_text(s["description"], lang)
    return {"enabled": True, "timezone": org.timezone, "today": booking.today(org).isoformat(), "services": services}


@router.get("/{slug}/slots")
def booking_slots(
    slug: str,
    service_id: int,
    request: Request,
    start: date | None = None,
    days: int = 7,
    lang: str | None = None,
    db: Session = Depends(get_db),
):
    _rate_limit(request)
    org = _org(db, slug)
    lang = _lang(org, lang)
    s = db.get(Service, service_id)
    if not booking.is_open(db, org) or not s or s.org_id != org.id or not s.active:
        raise HTTPException(404, i18n.error(lang, "Booking isn't available."))
    first = max(start or booking.today(org), booking.today(org))
    return booking.availability(db, org, s, first, max(1, min(days, 14)), lang)


@router.post("/{slug}/appointments", status_code=201)
def book_online(slug: str, body: BookIn, request: Request, db: Session = Depends(get_db)):
    _rate_limit(request)
    org = _org(db, slug)
    lang = _lang(org, body.lang)
    if not booking.is_open(db, org):
        raise HTTPException(404, i18n.error(lang, "Booking isn't available."))
    try:
        a = booking.book(
            db, org, body.service_id, body.start, body.name, body.contact, body.note, channel="web", lang=lang
        )
    except booking.BookingError as e:
        raise HTTPException(400, i18n.error(lang, str(e))) from e
    return {
        "id": a.id,
        "service": i18n.business_text(a.service_name, lang),
        "when": booking.when_text(a, org, lang),
        "timezone": org.timezone,
        "emailed": booking.is_email(a.customer_contact),
    }


@router.post("/{slug}/ask")
def public_ask(slug: str, body: AskRequest, request: Request, db: Session = Depends(get_db)):
    _rate_limit(request)
    org = _org(db, slug)
    if not plans.answering(org):  # trial ended or plan cancelled: the chat says so instead of answering
        raise HTTPException(403, PAUSED)
    chat = chats.for_visitor(db, org, body.chat_id, request.headers.get("x-chat-key", ""))
    out: dict = {}
    allowed = languages(org)
    lang = language.pick(body.question, body.lang, allowed) if len(allowed) > 1 else "en"
    if not chat:  # first question (or the last chat was ended): start a conversation
        chat, key = chats.start(db, org, body.page, lang)
        out["chat_key"] = key
    elif chat.lang != lang:
        chat.lang = lang
        db.commit()
    out["chat_id"] = chat.id
    out["lang"] = lang
    chats.note_visitor(db, chat, body.visitor_id, body.tz, request.headers.get("user-agent", ""), body.page)
    try:
        chats.add(db, chat, "visitor", body.question)
        if chat.status == "human":
            # Someone from the team is in the chat: AskOwl stays quiet and the message goes to them.
            return out | {"answer": None, "handoff": False, "human": True}
        if booking.wants_booking(body.question) and booking.is_open(db, org):
            # Booking requests open the booking form in the chat instead of searching the documents.
            text = i18n.t(lang, "book_start")
            m = chats.add(db, chat, "ai", text)
            return out | {"answer": text, "handoff": False, "booking": True, "message_id": m.id}
        answer = rag.answer(db, org, body.question, lang, channel="chat", history=chats.history(db, chat))
        ticket = tickets.create(db, org, answer, channel="web", chat_id=chat.id)
        m = chats.add(db, chat, "ai", answer.answer, ticket_id=ticket.id)
    except chats.ChatError as e:
        raise HTTPException(400, str(e)) from e
    routed_note = ""
    if answer.handoff and chat.status == "ai":
        chat.status = "waiting"  # shows at the top of the team's Inbox
        db.commit()
        if not office.is_closed(org):  # after hours the customer is told when the team is back instead
            from app.services import routing

            routed_note = routing.customer_note(org, getattr(ticket, "routed_to", None), lang)
            chats.add(db, chat, "system", routed_note)
    out |= {
        "answer": answer.answer,
        "handoff": answer.handoff,
        "ticket_id": ticket.id,
        "message_id": m.id,
        "translated": answer.translated,
    }
    if answer.handoff and office.is_closed(org):
        out["after_hours"] = office.team_back(org, lang)
    if answer.handoff:
        out["contact_key"] = tickets.contact_key(ticket.id)  # lets this visitor leave an email or phone
    if routed_note:
        out["routing"] = routed_note
    return out


def _visitor_chat(db: Session, slug: str, chat_id: int, request: Request):
    if not poll_limit.allow(client_ip(request)):
        raise HTTPException(429, "Too many requests.")
    org = _org(db, slug)
    try:
        return chats.visitor_chat(db, org, chat_id, request.headers.get("x-chat-key", ""))
    except LookupError as e:
        raise HTTPException(404, "Chat not found.") from e


@router.post("/{slug}/chats/{chat_id}/typing", status_code=204)
def visitor_typing(slug: str, chat_id: int, request: Request, db: Session = Depends(get_db)):
    """The customer is typing: the person in the chat sees "Customer is typing…"."""
    chats.visitor_typing(db, _visitor_chat(db, slug, chat_id, request))


@router.post("/{slug}/chats/{chat_id}/rate")
def rate_chat(slug: str, chat_id: int, body: RatingIn, request: Request, db: Session = Depends(get_db)):
    """Thumbs up or down after a chat with a person."""
    if body.rating == 0:
        raise HTTPException(422, "Choose good or bad.")
    try:
        chats.rate(db, _visitor_chat(db, slug, chat_id, request), body.rating, body.comment)
    except chats.ChatError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True}


@router.get("/{slug}/chats/{chat_id}")
def chat_updates(
    slug: str,
    chat_id: int,
    request: Request,
    after: int = 0,
    history: bool = False,
    page: str = "",
    db: Session = Depends(get_db),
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
    if page:
        chats.note_visitor(db, chat, page=page)  # the page they're reading now, for the team
    return chats.visitor_state(db, chat, after, with_own=history)  # history: reopening the page shows everything


@router.post("/{slug}/tickets/{ticket_id}/contact")
def leave_contact(
    slug: str, ticket_id: int, body: ContactIn, request: Request, lang: str | None = None, db: Session = Depends(get_db)
):
    """A website visitor whose question went to the team leaves an email or phone number."""
    _rate_limit(request)
    org = _org(db, slug)
    lang = _lang(org, lang)
    try:
        t = tickets.add_contact(db, org, ticket_id, body.key, body.name, body.contact, body.answers)
    except LookupError as e:
        raise HTTPException(404, "Ticket not found.") from e
    except tickets.TicketError as e:
        raise HTTPException(400, i18n.error(lang, str(e))) from e
    if t.chat_id and (chat := db.get(Chat, t.chat_id)):
        chat.visitor_name, chat.visitor_contact = t.contact_name, t.contact
        db.commit()
    return {"ok": True, "contact": t.contact}
