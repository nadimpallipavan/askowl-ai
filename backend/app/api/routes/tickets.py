from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.models import Ticket
from app.db.session import get_db
from app.schemas import CloseQuestionIn, TicketUpdate
from app.services import evals, tickets

router = APIRouter(prefix="/api", tags=["tickets"])


@router.get("/tickets")
def list_tickets(
    status: str | None = Query(None, pattern=r"^(ai_resolved|handoff|closed)$"),
    limit: int = Query(100, ge=1, le=500),
    cur: Current = Depends(current),
    db: Session = Depends(get_db),
):
    return tickets.list_for(db, cur.org, status, limit)


@router.patch("/tickets/{ticket_id}")
def update_ticket(
    ticket_id: int, body: TicketUpdate, cur: Current = Depends(current), db: Session = Depends(get_db)
):
    """Staff closes a handed-off ticket (or reopens it) and can leave a note."""
    t = db.get(Ticket, ticket_id)
    if not t or t.org_id != cur.org.id:
        raise HTTPException(404, "Ticket not found.")
    t.status, t.note = body.status, body.note
    db.commit()
    return tickets.to_dict(t)


@router.post("/tickets/close-question")
def close_question(body: CloseQuestionIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Close every open handoff ticket that asked this question (e.g. after the documents were updated)."""
    from sqlalchemy import select

    from app.services.analytics import _key

    key, closed = _key(body.question), 0
    for t in db.scalars(select(Ticket).where(Ticket.org_id == cur.org.id, Ticket.status == "handoff")):
        if _key(t.question) == key:
            t.status, t.note = "closed", "Closed from Insights: the documents now answer this question."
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
