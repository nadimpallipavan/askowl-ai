from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.models import Ticket
from app.db.session import get_db
from app.schemas import TicketUpdate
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


@router.get("/stats")
def stats(cur: Current = Depends(current), db: Session = Depends(get_db)):
    latest = evals.latest(db, cur.org)
    return {
        "tickets": tickets.stats(db, cur.org),
        "eval": {k: v for k, v in latest.items() if k != "rows"} if latest else None,
    }
