"""Custom actions (admins): lookups in the business's own system, like order status."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, admin
from app.db.session import get_db
from app.services import actions

router = APIRouter(prefix="/api/actions", tags=["custom actions"])


class ActionIn(BaseModel):
    name: str = Field(..., max_length=60)
    keywords: str = Field(..., max_length=300)
    input_label: str = Field("order number", max_length=60)
    input_kind: str = Field("code", pattern=r"^(code|number|email|phone)$")
    url: str = Field(..., max_length=500)
    active: bool = True


class TestIn(BaseModel):
    value: str = Field(..., min_length=1, max_length=100)


@router.get("")
def list_actions(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return [actions.to_dict(a) for a in actions.list_for(db, cur.org)]


@router.post("", status_code=201)
def create(body: ActionIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        return actions.to_dict(actions.save(db, cur.org, body.model_dump()))
    except actions.ActionError as e:
        raise HTTPException(400, str(e)) from e


def _get(db: Session, cur: Current, action_id: int):
    try:
        return actions.get(db, cur.org, action_id)
    except LookupError as e:
        raise HTTPException(404, "Action not found.") from e


@router.put("/{action_id}")
def update(action_id: int, body: ActionIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        return actions.to_dict(actions.save(db, cur.org, body.model_dump(), _get(db, cur, action_id)))
    except actions.ActionError as e:
        raise HTTPException(400, str(e)) from e


@router.delete("/{action_id}", status_code=204)
def delete(action_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    db.delete(_get(db, cur, action_id))
    db.commit()


@router.post("/{action_id}/test")
def test(action_id: int, body: TestIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return actions.test(db, cur.org, _get(db, cur, action_id), body.value.strip())
