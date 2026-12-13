"""Twilio webhooks, one line per business: /voice/<slug>/incoming."""

from fastapi import APIRouter, Depends, Form
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Organization
from app.db.session import get_db
from app.services import voice

router = APIRouter(prefix="/voice", tags=["voice"])


def _xml(body: str) -> Response:
    return Response(body, media_type="application/xml")


def _org(db: Session, slug: str) -> Organization | None:
    return db.scalar(select(Organization).where(Organization.slug == slug))


@router.post("/{slug}/incoming")
def voice_incoming(slug: str, db: Session = Depends(get_db)):
    org = _org(db, slug)
    return _xml(voice.incoming(org) if org else voice.unknown_line())


@router.post("/{slug}/respond")
def voice_respond(
    slug: str,
    SpeechResult: str = Form(""),  # noqa: N803 (Twilio field names)
    From: str = Form(""),  # noqa: N803
    CallSid: str = Form(""),  # noqa: N803
    db: Session = Depends(get_db),
):
    org = _org(db, slug)
    if not org:
        return _xml(voice.unknown_line())
    return _xml(voice.respond(db, org, SpeechResult, From, CallSid))
