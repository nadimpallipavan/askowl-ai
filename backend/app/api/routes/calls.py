"""Phone calls (every role): list with outcome and summary, and each call's full transcript."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.session import get_db
from app.services import calls

router = APIRouter(prefix="/api/calls", tags=["phone calls"])


@router.get("")
def list_calls(
    days: int = Query(30, ge=1, le=365),
    call_id: str = Query("", max_length=120),
    cur: Current = Depends(current),
    db: Session = Depends(get_db),
):
    return calls.list_for(db, cur.org, days, call_id)


@router.get("/{call_pk}")
def get_call(call_pk: int, cur: Current = Depends(current), db: Session = Depends(get_db)):
    try:
        return calls.to_dict(db, cur.org, calls.get(db, cur.org, call_pk), full=True)
    except LookupError as e:
        raise HTTPException(404, "Call not found.") from e
