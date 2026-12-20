"""Reports (admins and owners): how AskOwl and the team did, and the morning summary email setting."""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import Current, admin
from app.db.session import get_db
from app.services import reports

router = APIRouter(prefix="/api/reports", tags=["reports"])


class SummaryIn(BaseModel):
    on: bool


@router.get("")
def get_report(days: int = Query(30, ge=1, le=365), cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return reports.build(db, cur.org, days) | {"daily_summary": cur.org.daily_summary}


@router.put("/summary")
def daily_summary(body: SummaryIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    cur.org.daily_summary = body.on
    db.commit()
    return {"daily_summary": cur.org.daily_summary}
