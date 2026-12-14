from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.models import Ticket
from app.db.session import get_db
from app.schemas import AssignIn, CloseQuestionIn, NoteIn, TicketUpdate
from app.services import evals, tickets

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
    t = tickets.set_status(db, cur.user, _ticket(db, cur, ticket_id), body.status, body.note)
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
    }
