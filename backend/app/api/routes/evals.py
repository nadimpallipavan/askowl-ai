import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.db.models import EvalCase
from app.db.session import get_db
from app.schemas import EvalCaseIn
from app.services import evals

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.get("/cases")
def list_cases(cur: Current = Depends(current), db: Session = Depends(get_db)):
    rows = db.scalars(select(EvalCase).where(EvalCase.org_id == cur.org.id).order_by(EvalCase.id))
    return [evals.case_to_dict(c) for c in rows]


@router.post("/cases", status_code=201)
def add_case(body: EvalCaseIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    c = EvalCase(
        org_id=cur.org.id,
        question=body.question.strip(),
        expected_keywords=json.dumps([k.strip() for k in body.expected_keywords if k.strip()]),
        should_handoff=body.should_handoff,
    )
    db.add(c)
    db.commit()
    return evals.case_to_dict(c)


@router.delete("/cases/{case_id}", status_code=204)
def delete_case(case_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    c = db.get(EvalCase, case_id)
    if not c or c.org_id != cur.org.id:
        raise HTTPException(404, "Test question not found.")
    db.delete(c)
    db.commit()


@router.post("/run")
def run_eval(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return evals.run(db, cur.org)


@router.get("/latest")
def eval_latest(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return evals.latest(db, cur.org) or {}
