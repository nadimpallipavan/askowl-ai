"""AskOwl HQ: the server owner's view of every business. Only for PLATFORM_ADMINS."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.session import get_db
from app.services import hq

router = APIRouter(prefix="/api/hq", tags=["hq"])


def owner(cur: Current = Depends(current)) -> Current:
    if not hq.is_admin(cur.user):
        raise HTTPException(404, "Not found.")  # don't reveal that HQ exists
    return cur


class ExtendIn(BaseModel):
    days: int = Field(7, ge=1, le=60)


class FreeIn(BaseModel):
    free: bool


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
    return _row(db, org_id)


@router.post("/businesses/{org_id}/free")
def set_free(org_id: int, body: FreeIn, cur: Current = Depends(owner), db: Session = Depends(get_db)):
    try:
        hq.set_free(db, org_id, body.free, cur.user)
    except hq.HQError as e:
        raise HTTPException(400, str(e)) from e
    return _row(db, org_id)
