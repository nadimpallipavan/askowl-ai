"""Public endpoints used by the chat widget on a business's own website. No login needed."""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.core.ratelimit import Limiter, client_ip
from app.db.models import Organization
from app.db.session import get_db
from app.schemas import AskRequest
from app.services import rag, tickets

router = APIRouter(prefix="/api/public", tags=["public widget"])

widget_limit = Limiter(config.PUBLIC_RATE_LIMIT, 60)  # questions per visitor per minute


def _rate_limit(request: Request) -> None:
    if not widget_limit.allow(client_ip(request)):
        raise HTTPException(429, "Too many questions. Please wait a minute.")


def _org(db: Session, slug: str) -> Organization:
    org = db.scalar(select(Organization).where(Organization.slug == slug))
    if not org:
        raise HTTPException(404, "Unknown business.")
    return org


@router.get("/{slug}/config")
def widget_config(slug: str, db: Session = Depends(get_db)):
    org = _org(db, slug)
    return {
        "name": org.name,
        "color": org.widget_color,
        "greeting": org.greeting or f"Hi! I'm the {org.name} assistant. How can I help?",
    }


@router.post("/{slug}/ask")
def public_ask(slug: str, body: AskRequest, request: Request, db: Session = Depends(get_db)):
    _rate_limit(request)
    org = _org(db, slug)
    answer = rag.answer(db, org, body.question)
    ticket = tickets.create(db, org, answer, channel="web")
    return {"answer": answer.answer, "handoff": answer.handoff, "ticket_id": ticket.id}
