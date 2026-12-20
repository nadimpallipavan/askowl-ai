"""AskOwl HQ: the server owner's view of every business. Only for PLATFORM_ADMINS."""

from datetime import UTC, date, datetime, time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.session import get_db
from app.services import crm, hq

router = APIRouter(prefix="/api/hq", tags=["hq"])


def owner(cur: Current = Depends(current)) -> Current:
    if not hq.is_admin(cur.user):
        raise HTTPException(404, "Not found.")  # don't reveal that HQ exists
    return cur


class ExtendIn(BaseModel):
    days: int = Field(7, ge=1, le=60)


class FreeIn(BaseModel):
    free: bool


class NoteIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=4000)
    due: date | None = None  # a date makes it a follow-up


class DoneIn(BaseModel):
    done: bool


class TagsIn(BaseModel):
    tags: list[str] = Field(default_factory=list, max_length=8)


def _due(d: date | None) -> datetime | None:
    return datetime.combine(d, time(9, 0), tzinfo=UTC) if d else None


def _crm(fn, *args):
    try:
        return fn(*args)
    except crm.CrmError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e)) from e


@router.get("/summary")
def get_summary(cur: Current = Depends(owner), db: Session = Depends(get_db)):
    return hq.summary(db)


@router.get("/businesses")
def list_businesses(
    q: str = Query("", max_length=100),
    status: str = Query("", max_length=20),
    cur: Current = Depends(owner),
    db: Session = Depends(get_db),
):
    return {"businesses": hq.businesses(db, q, status)}


def _row(db: Session, org_id: int) -> dict:
    return next(r for r in hq.businesses(db) if r["id"] == org_id)


@router.post("/businesses/{org_id}/extend-trial")
def extend_trial(org_id: int, body: ExtendIn, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    try:
        hq.extend_trial(db, org_id, body.days, cur.user)
    except hq.HQError as e:
        raise HTTPException(400, str(e)) from e
    crm.event(db, org_id, f"Trial extended by {body.days} days", cur.user)
    return _row(db, org_id)


@router.post("/businesses/{org_id}/free")
def set_free(org_id: int, body: FreeIn, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    try:
        hq.set_free(db, org_id, body.free, cur.user)
    except hq.HQError as e:
        raise HTTPException(400, str(e)) from e
    crm.event(db, org_id, "Given free access" if body.free else "Free access ended (back to a trial)", cur.user)
    return _row(db, org_id)


# ---------------------------------------------------------------- CRM


@router.get("/businesses/{org_id}")
def business_record(org_id: int, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    return _crm(crm.record, db, org_id)


@router.post("/businesses/{org_id}/notes", status_code=201)
def add_business_note(org_id: int, body: NoteIn, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    return _crm(lambda: crm.add(db, cur.user, body.body, org_id=org_id, due_at=_due(body.due)))


@router.put("/businesses/{org_id}/tags")
def put_tags(org_id: int, body: TagsIn, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    return {"tags": _crm(crm.set_tags, db, org_id, body.tags)}


@router.get("/leads")
def list_leads(cur: Current = Depends(owner), db: Session = Depends(get_db)):
    return crm.leads(db)


@router.get("/leads/{ticket_id}/notes")
def get_lead_notes(ticket_id: int, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    return {"notes": _crm(crm.lead_notes, db, ticket_id)}


@router.post("/leads/{ticket_id}/notes", status_code=201)
def add_lead_note(ticket_id: int, body: NoteIn, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    return _crm(lambda: crm.add(db, cur.user, body.body, lead_id=ticket_id, due_at=_due(body.due)))


@router.get("/followups")
def list_followups(cur: Current = Depends(owner), db: Session = Depends(get_db)):
    return {"followups": crm.followups(db)}


@router.patch("/notes/{note_id}")
def mark_done(note_id: int, body: DoneIn, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    return _crm(crm.set_done, db, note_id, body.done)


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: int, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    _crm(crm.delete, db, note_id, cur.user)
