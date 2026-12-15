"""Phone numbers from AskOwl: search, get one, release it. Admins only for anything that costs money."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.db.session import get_db
from app.services import numbers

router = APIRouter(prefix="/api/numbers", tags=["phone numbers"])


class BuyIn(BaseModel):
    phone_number: str = Field(..., max_length=20)
    city: str = Field("", max_length=80)
    region: str = Field("", max_length=40)
    country: str = Field("US", max_length=2)


@router.get("")
def list_numbers(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return numbers.overview(db, cur.org) | {"can_manage": cur.user.role in ("owner", "admin")}


@router.get("/search")
def search_numbers(
    area_code: str = Query("", max_length=5),
    city: str = Query("", max_length=60),
    region: str = Query("", max_length=30),
    country: str = Query("US", max_length=2),
    cur: Current = Depends(admin),
):
    try:
        return {"numbers": numbers.search(area_code, city, region, country)}
    except numbers.NumberError as e:
        raise HTTPException(400, str(e)) from e


@router.post("")
def get_number(body: BuyIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        row = numbers.buy(db, cur.org, cur.user, body.phone_number, body.city, body.region, body.country)
    except numbers.NumberError as e:
        raise HTTPException(400, str(e)) from e
    return numbers.to_dict(row)


@router.delete("/{number_id}")
def release_number(number_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        row = numbers.release(db, cur.org, number_id)
    except numbers.NumberError as e:
        raise HTTPException(400, str(e)) from e
    return numbers.to_dict(row)
