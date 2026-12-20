"""Contacts (every role): each customer's details and full history across chat, phone, bookings and email."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.session import get_db
from app.services import contacts

router = APIRouter(prefix="/api/contacts", tags=["contacts"])


class ContactIn(BaseModel):
    name: str = Field("", max_length=100)
    notes: str = Field("", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=8)


@router.get("")
def list_contacts(
    q: str = Query("", max_length=100),
    tag: str = Query("", max_length=24),
    cur: Current = Depends(current),
    db: Session = Depends(get_db),
):
    return contacts.list_for(db, cur.org, q, tag)[:500]


@router.get("/profile")
def profile(key: str = Query(..., max_length=220), cur: Current = Depends(current), db: Session = Depends(get_db)):
    try:
        return contacts.profile(db, cur.org, key)
    except LookupError as e:
        raise HTTPException(404, "Customer not found.") from e


@router.put("/profile")
def save(
    body: ContactIn,
    key: str = Query(..., max_length=220),
    cur: Current = Depends(current),
    db: Session = Depends(get_db),
):
    try:
        return contacts.save(db, cur.org, key, body.name, body.notes, body.tags)
    except LookupError as e:
        raise HTTPException(404, "Customer not found.") from e
