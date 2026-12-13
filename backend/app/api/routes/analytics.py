from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.session import get_db
from app.services import analytics

router = APIRouter(prefix="/api", tags=["insights"])


@router.get("/analytics")
def get_analytics(
    days: int = Query(30, ge=1, le=365), cur: Current = Depends(current), db: Session = Depends(get_db)
):
    """Conversations per day, channels, knowledge gaps, top sections, estimated savings."""
    return analytics.build(db, cur.org, days)
