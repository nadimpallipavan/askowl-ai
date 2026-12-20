"""Saved replies: everyone on the team can use them; admins and owners manage them."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.db.session import get_db
from app.schemas import SavedReplyIn
from app.services import saved_replies

router = APIRouter(prefix="/api/saved-replies", tags=["saved replies"])


@router.get("")
def list_replies(cur: Current = Depends(current), db: Session = Depends(get_db)):
    saved_replies.seed(db, cur.org)
    return saved_replies.list_for(db, cur.org)


@router.post("", status_code=201)
def create(body: SavedReplyIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        return saved_replies.create(db, cur.org, body.shortcut, body.title, body.body)
    except saved_replies.SavedReplyError as e:
        raise HTTPException(400, str(e)) from e


@router.put("/{reply_id}")
def update(reply_id: int, body: SavedReplyIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        return saved_replies.update(db, cur.org, reply_id, body.shortcut, body.title, body.body)
    except LookupError as e:
        raise HTTPException(404, "Saved reply not found.") from e
    except saved_replies.SavedReplyError as e:
        raise HTTPException(400, str(e)) from e


@router.delete("/{reply_id}", status_code=204)
def delete(reply_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        saved_replies.delete(db, cur.org, reply_id)
    except LookupError as e:
        raise HTTPException(404, "Saved reply not found.") from e
