"""Developers: API keys for the business's own systems (admins), and what the dashboard's quick start needs."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import Current, admin
from app.core import config
from app.db.session import get_db
from app.schemas import ApiKeyIn
from app.services import apikeys, plans

router = APIRouter(prefix="/api/developer", tags=["developer"])


@router.get("")
def overview(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return {
        "base_url": config.PUBLIC_BASE_URL.rstrip("/") + "/v1",
        "docs_url": config.PUBLIC_BASE_URL.rstrip("/") + "/developers/",
        "spec_url": config.PUBLIC_BASE_URL.rstrip("/") + "/v1/openapi.json",
        "included": plans.has(cur.org, "api"),
        "keys": apikeys.listing(db, cur.org),
    }


@router.post("/keys", status_code=201, dependencies=[Depends(plans.require("api"))])
def create_key(body: ApiKeyIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """The full key is in this response only. Store it somewhere safe."""
    try:
        row, key = apikeys.create(db, cur.org, body.name, cur.user)
    except apikeys.ApiKeyError as e:
        raise HTTPException(400, str(e)) from e
    return apikeys.to_dict(row) | {"key": key}


@router.delete("/keys/{key_id}")
def revoke_key(key_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        return apikeys.to_dict(apikeys.revoke(db, cur.org, key_id))
    except LookupError as e:
        raise HTTPException(404, "Key not found.") from e
