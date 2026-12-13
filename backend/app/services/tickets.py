"""Tickets: every phone call, widget chat and playground question is logged per business."""

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Organization, Ticket
from app.services.rag import Answer


def create(
    db: Session, org: Organization, answer: Answer, channel: str, caller: str = "", call_id: str = ""
) -> Ticket:
    t = Ticket(
        org_id=org.id,
        channel=channel,
        caller=caller[:100],
        call_id=call_id[:100],
        question=answer.question,
        answer=answer.answer,
        confidence=answer.confidence,
        status="handoff" if answer.handoff else "ai_resolved",
        sources=json.dumps(answer.sources),
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def to_dict(t: Ticket) -> dict:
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
    }


def list_for(db: Session, org: Organization, status: str | None = None, limit: int = 100) -> list[dict]:
    q = select(Ticket).where(Ticket.org_id == org.id)
    if status:
        q = q.where(Ticket.status == status)
    rows = db.scalars(q.order_by(Ticket.id.desc()).limit(limit)).all()
    return [to_dict(t) for t in rows]


def stats(db: Session, org: Organization) -> dict:
    rows = dict(
        db.execute(
            select(Ticket.status, func.count()).where(Ticket.org_id == org.id).group_by(Ticket.status)
        ).all()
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
