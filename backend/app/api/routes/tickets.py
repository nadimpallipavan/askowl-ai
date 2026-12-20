from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.models import Appointment, Chat, ChatMessage, SiteImport, Ticket, TicketEvent
from app.db.session import get_db
from app.schemas import AssignIn, CloseQuestionIn, NoteIn, ReplyIn, TicketUpdate
from app.services import evals, install, tickets

router = APIRouter(prefix="/api", tags=["tickets"])


@router.get("/tickets")
def list_tickets(
    status: str | None = Query(None, pattern=r"^(ai_resolved|handoff|closed)$"),
    assigned: str | None = Query(None, pattern=r"^(me|none)$"),
    limit: int = Query(100, ge=1, le=500),
    cur: Current = Depends(current),
    db: Session = Depends(get_db),
):
    return tickets.list_for(db, cur.org, status, limit, assigned, cur.user)


def _ticket(db: Session, cur: Current, ticket_id: int) -> Ticket:
    try:
        return tickets.get(db, cur.org, ticket_id)
    except LookupError as e:
        raise HTTPException(404, "Ticket not found.") from e


@router.get("/tickets/{ticket_id}")
def ticket_detail(ticket_id: int, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return tickets.detail(db, _ticket(db, cur, ticket_id))


@router.patch("/tickets/{ticket_id}")
def update_ticket(ticket_id: int, body: TicketUpdate, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Staff closes a handed-off ticket (or reopens it) and can leave a note."""
    try:
        t = tickets.set_status(db, cur.user, _ticket(db, cur, ticket_id), body.status, body.note, body.notify_customer)
    except tickets.TicketError as e:
        raise HTTPException(400, str(e)) from e
    return tickets.detail(db, t)


@router.post("/tickets/{ticket_id}/reply")
def reply_ticket(ticket_id: int, body: ReplyIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Email the team's answer to the customer who was passed to a person."""
    try:
        t = tickets.reply(db, cur.user, _ticket(db, cur, ticket_id), body.body, body.close)
    except tickets.TicketError as e:
        raise HTTPException(400, str(e)) from e
    return tickets.detail(db, t)


@router.post("/tickets/{ticket_id}/assign")
def assign_ticket(ticket_id: int, body: AssignIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    try:
        t = tickets.assign(db, cur.user, _ticket(db, cur, ticket_id), body.user_id)
    except tickets.TicketError as e:
        raise HTTPException(400, str(e)) from e
    return tickets.detail(db, t)


@router.post("/tickets/{ticket_id}/notes", status_code=201)
def add_note(ticket_id: int, body: NoteIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    try:
        t = tickets.add_note(db, cur.user, _ticket(db, cur, ticket_id), body.body)
    except tickets.TicketError as e:
        raise HTTPException(400, str(e)) from e
    return tickets.detail(db, t)


@router.get("/members")
def members(cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Everyone on the team (names only), for assigning tickets. Any role can see this."""
    from sqlalchemy import select

    from app.db.models import User

    rows = db.scalars(select(User).where(User.org_id == cur.org.id).order_by(User.name, User.email)).all()
    return [{"id": u.id, "name": u.name or u.email, "role": u.role} for u in rows]


@router.post("/tickets/close-question")
def close_question(body: CloseQuestionIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Close every open handoff ticket that asked this question (e.g. after the documents were updated)."""
    from sqlalchemy import select

    from app.services.analytics import _key

    key, closed = _key(body.question), 0
    for t in db.scalars(select(Ticket).where(Ticket.org_id == cur.org.id, Ticket.status == "handoff")).all():
        if _key(t.question) == key:
            tickets.set_status(
                db, cur.user, t, "closed", "Closed from Insights: the documents now answer this question."
            )
            closed += 1
    db.commit()
    return {"tickets_closed": closed}


@router.get("/stats")
def stats(cur: Current = Depends(current), db: Session = Depends(get_db)):
    latest = evals.latest(db, cur.org)
    return {
        "tickets": tickets.stats(db, cur.org),
        "eval": {k: v for k, v in latest.items() if k != "rows"} if latest else None,
        "install": install.status(cur.org) | {"phone": install.phone_connected(db, cur.org)},
    }


@router.get("/pulse")
def pulse(cur: Current = Depends(current), db: Session = Depends(get_db)):
    """A tiny summary the dashboard checks every few seconds, so new handoffs, bookings and changes
    show up without reloading. Cheap on purpose: a few indexed counts and maximums."""
    org_id = cur.org.id
    open_handoffs = db.scalar(
        select(func.count(Ticket.id)).where(
            Ticket.org_id == org_id, Ticket.status == "handoff", Ticket.channel != "playground"
        )
    )
    last_ticket = db.scalar(select(func.max(Ticket.id)).where(Ticket.org_id == org_id)) or 0
    last_event = (
        db.scalar(
            select(func.max(TicketEvent.id))
            .join(Ticket, Ticket.id == TicketEvent.ticket_id)
            .where(Ticket.org_id == org_id)
        )
        or 0
    )
    appts = db.execute(
        select(func.max(Appointment.id), func.count(Appointment.id).filter(Appointment.status == "cancelled")).where(
            Appointment.org_id == org_id
        )
    ).one()
    handoff = db.scalars(
        select(Ticket)
        .where(Ticket.org_id == org_id, Ticket.status == "handoff", Ticket.channel != "playground")
        .order_by(Ticket.id.desc())
        .limit(1)
    ).first()
    booking = db.scalars(
        select(Appointment)
        .where(Appointment.org_id == org_id, Appointment.status == "booked")
        .order_by(Appointment.id.desc())
        .limit(1)
    ).first()
    since = datetime.now(UTC) - timedelta(hours=48)
    waiting = db.scalars(
        select(Chat)
        .where(Chat.org_id == org_id, Chat.status == "waiting", Chat.last_message_at >= since)
        .order_by(Chat.id.desc())
    ).all()
    my_chat_msg = db.scalar(
        select(func.max(ChatMessage.id)).where(ChatMessage.org_id == org_id, ChatMessage.sender == "visitor")
    )
    importing = db.scalar(
        select(func.count(SiteImport.id)).where(SiteImport.org_id == org_id, SiteImport.status == "running")
    )
    from app.services import inbox, routing

    routing.seen(db, cur.user)  # the dashboard is open: this person can take customers
    routing.maybe_drain(db, cur.org, cur.user)
    box = inbox.counts(db, cur.org, cur.user)
    mine_latest = db.scalar(
        select(func.max(Ticket.id)).where(
            Ticket.org_id == org_id, Ticket.status == "handoff", Ticket.assigned_to_id == cur.user.id
        )
    )
    return {
        "inbox_open": box["open"],
        "inbox_mine": box["mine"],
        "inbox_late": box["late"],
        "mine_latest": mine_latest or 0,  # the newest customer given to me (the dashboard alerts on a change)
        "my_status": cur.user.agent_status,
        "open_handoffs": open_handoffs or 0,
        "last_ticket": last_ticket,
        "last_event": last_event,
        "last_appointment": appts[0] or 0,
        "cancelled_appointments": appts[1] or 0,
        "kb_version": cur.org.kb_version,
        "importing": bool(importing),
        "waiting_chats": len(waiting),
        "latest_waiting_chat": waiting[0].id if waiting else 0,
        "last_chat_message": my_chat_msg or 0,
        "latest_handoff": {
            "id": handoff.id,
            "question": handoff.question[:200],
            "contact_name": handoff.contact_name,
            "channel": handoff.channel,
            "assigned": bool(handoff.assigned_to_id),  # given to someone: the others aren't alerted
        }
        if handoff
        else None,
        "latest_booking": {
            "id": booking.id,
            "service": booking.service_name,
            "customer_name": booking.customer_name,
            "start": booking.start_at.isoformat(),
        }
        if booking
        else None,
    }
