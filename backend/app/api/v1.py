"""The AskOwl API, version 1: for a business's own website, app or back office.

Mounted at /v1 as its own small app, so its public spec (/v1/openapi.json) lists only these endpoints.
Every request needs an API key: "Authorization: Bearer aok_..." (or "X-API-Key: aok_...").
Keys are made in the dashboard (Developers) and work on Growth, Pro, the free trial and early access.
Each key may make RATE_LIMIT requests a minute. Errors are {"detail": "..."} with the usual HTTP status.

Keys are secret: call the API from a server, never from code that runs in a visitor's browser.
(For a chat on a website, the widget needs no key.)
"""

from dataclasses import dataclass
from datetime import date, datetime

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.core.ratelimit import Limiter
from app.db.models import Document, Organization, Service, Ticket
from app.db.session import get_db
from app.services import apikeys, booking, calls, documents, i18n, language, numbers, plans, rag, tickets
from app.version import VERSION

RATE_LIMIT = 120  # requests a minute, per key
key_limit = Limiter(RATE_LIMIT, 60)


@dataclass
class Client:
    org: Organization
    key_id: int


def client(
    authorization: str = Header("", description="Bearer aok_..."),
    x_api_key: str = Header("", alias="X-API-Key"),
    db: Session = Depends(get_db),
) -> Client:
    key = x_api_key or (authorization[7:].strip() if authorization.lower().startswith("bearer ") else "")
    row = apikeys.find(db, key)
    if row is None:
        raise HTTPException(401, "Missing or invalid API key. Send it as: Authorization: Bearer aok_...")
    if not key_limit.allow(str(row.id)):
        raise HTTPException(429, f"Too many requests. Each key can make {RATE_LIMIT} a minute.")
    org = db.get(Organization, row.org_id)
    if not plans.has(org, "api"):
        raise HTTPException(402, "The API is part of the Growth and Pro plans. Choose a plan in Billing.")
    apikeys.touch(db, row)
    return Client(org, row.id)


router = APIRouter(dependencies=[Depends(client)])


# ---------------------------------------------------------------- inputs
class AnswerIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000, description="What the customer asked.")
    lang: str | None = Field(None, description='"en" or "es". Left out: worked out from the question.')
    customer: str = Field("", max_length=100, description="Optional: who asked (name, email or your own ID).")


class ContactIn(BaseModel):
    name: str = Field("", max_length=100)
    contact: str = Field(..., min_length=3, max_length=200, description="Email address or phone number.")
    answers: dict[str, str] = Field(default_factory=dict, description="Answers to your intake questions, by id.")


class BookingIn(BaseModel):
    service_id: int
    start: datetime = Field(..., description="A start time from /v1/availability (ISO 8601).")
    name: str = Field(..., min_length=1, max_length=100)
    contact: str = Field(..., min_length=3, max_length=200)
    note: str = Field("", max_length=1000)
    lang: str = Field("en", description='Language of the confirmation email: "en" or "es".')


class KnowledgeIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=200, description="Shown as the source of answers.")
    text: str = Field(..., min_length=1, max_length=200_000, description="Plain text or Markdown (## headings).")
    source_url: str = Field("", max_length=500)


# ---------------------------------------------------------------- endpoints
@router.get("/me", summary="The business this key belongs to")
def me(c: Client = Depends(client), db: Session = Depends(get_db)):
    st = plans.state(c.org)
    return {
        "business": c.org.name,
        "slug": c.org.slug,
        "plan": st["plan"],
        "status": st["status"],
        "answering": st["answering"],
        "languages": i18n.org_languages(c.org),
        "phone_numbers": [n.number for n in numbers.live(db, c.org) if n.status == "active"],
        "api_version": "1",
        "app_version": VERSION,
    }


@router.post("/answers", summary="Ask a question, get an answer", tags=["Answers"])
def answer(body: AnswerIn, c: Client = Depends(client), db: Session = Depends(get_db)):
    """Answers from the business's own information, exactly as the chat and phone do. Questions it can't
    answer are handed to the team as a ticket (handoff: true); add the customer's details with
    POST /v1/tickets/{id}/contact."""
    if not plans.answering(c.org):
        raise HTTPException(403, "The assistant isn't answering: the trial has ended or the plan isn't active.")
    allowed = i18n.org_languages(c.org)
    lang = language.pick(body.question, body.lang, allowed) if len(allowed) > 1 else "en"
    a = rag.answer(db, c.org, body.question, lang)
    t = tickets.create(db, c.org, a, channel="api", caller=body.customer)
    return {
        "answer": a.answer,
        "handoff": a.handoff,
        "lang": a.lang,
        "translated": a.translated,
        "sources": [{"source": s["source"], "section": s["section"]} for s in a.sources],
        "ticket_id": t.id,
    }


def _ticket(db: Session, c: Client, ticket_id: int) -> Ticket:
    try:
        return tickets.get(db, c.org, ticket_id)
    except LookupError as e:
        raise HTTPException(404, "Ticket not found.") from e


def _ticket_out(t: dict) -> dict:
    keep = ("id", "channel", "question", "answer", "status", "created_at", "contact_name", "contact",
            "caller", "intake", "lang", "question_en", "after_hours")  # fmt: skip
    return {k: t.get(k) for k in keep if k in t}


@router.get("/tickets", summary="List tickets", tags=["Tickets"])
def list_tickets(
    status: str | None = Query(None, description="handoff (needs the team), ai_resolved or closed"),
    limit: int = Query(50, ge=1, le=200),
    c: Client = Depends(client),
    db: Session = Depends(get_db),
):
    return {"tickets": [_ticket_out(t) for t in tickets.list_for(db, c.org, status, limit)]}


@router.get("/tickets/{ticket_id}", summary="One ticket", tags=["Tickets"])
def get_ticket(ticket_id: int, c: Client = Depends(client), db: Session = Depends(get_db)):
    return _ticket_out(tickets.to_dict(_ticket(db, c, ticket_id)))


@router.post("/tickets/{ticket_id}/contact", summary="Add the customer's contact details", tags=["Tickets"])
def ticket_contact(ticket_id: int, body: ContactIn, c: Client = Depends(client), db: Session = Depends(get_db)):
    """For a handed-off question: the team gets the usual email, push and webhook alerts."""
    _ticket(db, c, ticket_id)
    try:
        key = tickets.contact_key(ticket_id)
        t = tickets.add_contact(db, c.org, ticket_id, key, body.name, body.contact, body.answers)
    except tickets.TicketError as e:
        raise HTTPException(400, str(e)) from e
    return _ticket_out(tickets.to_dict(t))


@router.get("/services", summary="Services customers can book", tags=["Booking"])
def list_services(c: Client = Depends(client), db: Session = Depends(get_db)):
    return {
        "booking_on": booking.is_open(db, c.org),
        "timezone": c.org.timezone,
        "services": [booking.service_dict(s) for s in booking.services(db, c.org, active_only=True)],
    }


@router.get("/availability", summary="Free times for a service", tags=["Booking"])
def availability(
    service_id: int,
    start: date | None = Query(None, description="First day (YYYY-MM-DD). Default: today."),
    days: int = Query(7, ge=1, le=14),
    lang: str = Query("en"),
    c: Client = Depends(client),
    db: Session = Depends(get_db),
):
    s = db.get(Service, service_id)
    if not booking.is_open(db, c.org) or not s or s.org_id != c.org.id or not s.active:
        raise HTTPException(404, "Booking isn't available for that service.")
    first = max(start or booking.today(c.org), booking.today(c.org))
    return {"timezone": c.org.timezone, "days": booking.availability(db, c.org, s, first, days, lang)}


@router.post("/appointments", status_code=201, summary="Book an appointment", tags=["Booking"])
def book(body: BookingIn, c: Client = Depends(client), db: Session = Depends(get_db)):
    """Re-checks the time is free (never double-booked), emails a confirmation if the contact is an
    email, alerts the team and sends the appointment.booked webhook."""
    if not booking.is_open(db, c.org):
        raise HTTPException(404, "Online booking is turned off for this business.")
    lang = body.lang if body.lang in ("en", "es") else "en"
    try:
        a = booking.book(db, c.org, body.service_id, body.start, body.name, body.contact, body.note,
                         channel="api", lang=lang)  # fmt: skip
    except booking.BookingError as e:
        raise HTTPException(400, str(e)) from e
    return booking.appointment_dict(a, booking.zone(c.org)) | {"when_text": booking.when_text(a, c.org, lang)}


@router.get("/appointments", summary="List appointments", tags=["Booking"])
def list_appointments(
    scope: str = Query("upcoming", pattern="^(upcoming|past|cancelled)$"),
    c: Client = Depends(client),
    db: Session = Depends(get_db),
):
    return {"appointments": booking.list_appointments(db, c.org, scope)}


@router.delete("/appointments/{appointment_id}", summary="Cancel an appointment", tags=["Booking"])
def cancel(appointment_id: int, c: Client = Depends(client), db: Session = Depends(get_db)):
    try:
        a = booking.cancel(db, c.org, appointment_id)
    except LookupError as e:
        raise HTTPException(404, "Appointment not found.") from e
    return booking.appointment_dict(a, booking.zone(c.org))


def _doc(d: Document) -> dict:
    return {"id": d.id, "title": d.filename, "chars": d.chars, "sections": d.chunk_count,
            "source_url": d.source_url, "created_at": d.created_at.isoformat()}  # fmt: skip


@router.get("/knowledge", summary="What the assistant knows", tags=["Knowledge"])
def list_knowledge(c: Client = Depends(client), db: Session = Depends(get_db)):
    rows = db.scalars(select(Document).where(Document.org_id == c.org.id).order_by(Document.id.desc()))
    return {"documents": [_doc(d) for d in rows]}


@router.post("/knowledge", status_code=201, summary="Teach it something new", tags=["Knowledge"])
def add_knowledge(body: KnowledgeIn, c: Client = Depends(client), db: Session = Depends(get_db)):
    """Add a price list, policy or FAQ as text. Use Markdown headings (## Prices) to split it into sections.
    It's used for answers straight away."""
    title = " ".join(body.title.split())[:200]
    try:
        d = documents.add_text(db, c.org, title, body.text, "text/markdown", body.source_url)
    except documents.EmptyDocumentError as e:
        raise HTTPException(400, str(e)) from e
    return _doc(d)


@router.delete("/knowledge/{document_id}", summary="Remove a document", tags=["Knowledge"])
def delete_knowledge(document_id: int, c: Client = Depends(client), db: Session = Depends(get_db)):
    d = db.get(Document, document_id)
    if not d or d.org_id != c.org.id:
        raise HTTPException(404, "Document not found.")
    documents.delete_document(db, c.org, d)
    return {"deleted": document_id}


@router.get("/calls", summary="Recent phone calls", tags=["Calls"])
def list_calls(days: int = Query(30, ge=1, le=365), c: Client = Depends(client), db: Session = Depends(get_db)):
    return {"calls": calls.list_for(db, c.org, days)}


@router.get("/calls/{call_id}", summary="One call, with its transcript", tags=["Calls"])
def get_call(call_id: int, c: Client = Depends(client), db: Session = Depends(get_db)):
    try:
        return calls.to_dict(db, c.org, calls.get(db, c.org, call_id), full=True)
    except LookupError as e:
        raise HTTPException(404, "Call not found.") from e


def create_v1() -> FastAPI:
    api = FastAPI(
        title="AskOwl API",
        version="1",
        description=(
            "Answers, tickets, booking, knowledge and calls for your own website, app or back office. "
            "Authenticate with an API key from the dashboard (Developers): `Authorization: Bearer aok_...`. "
            f"Guide: {config.PUBLIC_BASE_URL.rstrip('/')}/developers/"
        ),
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    api.include_router(router)
    return api
