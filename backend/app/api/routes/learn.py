"""Answers the team gave customers, offered to owners and admins to teach AskOwl (see services/learn.py)."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, admin
from app.db.models import AnswerSuggestion
from app.db.session import get_db
from app.services import learn

router = APIRouter(prefix="/api/learn", tags=["learning"])


class ApproveIn(BaseModel):
    question: str = Field("", max_length=500)
    answer: str = Field("", max_length=3000)


def _get(db: Session, cur: Current, sid: int) -> AnswerSuggestion:
    s = db.get(AnswerSuggestion, sid)
    if not s or s.org_id != cur.org.id or s.status != "pending":
        raise HTTPException(404, "That suggestion isn't waiting any more.")
    return s


@router.get("")
def list_pending(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return {"suggestions": [learn.to_dict(db, s) for s in learn.pending(db, cur.org)]}


@router.post("/{sid}/approve")
def approve(sid: int, body: ApproveIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    _doc, closed = learn.approve(db, cur.org, _get(db, cur, sid), cur.user, body.question, body.answer)
    return {"ok": True, "tickets_closed": closed}


@router.post("/{sid}/dismiss")
def dismiss(sid: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    learn.dismiss(db, _get(db, cur, sid))
    return {"ok": True}
