from fastapi import APIRouter, Query

from app.services import evals, tickets

router = APIRouter(prefix="/api", tags=["tickets"])


@router.get("/tickets")
def list_tickets(limit: int = Query(50, ge=1, le=500)):
    return tickets.list_tickets(limit)


@router.get("/stats")
def stats():
    latest = evals.latest()
    return {
        "tickets": tickets.stats(),
        "eval": {k: v for k, v in latest.items() if k != "rows"} if latest else None,
    }
