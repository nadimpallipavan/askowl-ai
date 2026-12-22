"""Connected tools (MCP), for owners and admins: connect a tool server, pick the tools AskOwl may use."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, admin
from app.core.ratelimit import Limiter
from app.db.models import ToolServer
from app.db.session import get_db
from app.services import plans, tools

router = APIRouter(prefix="/api/tools", tags=["connected tools"])
connect_limit = Limiter(10, 3600)  # connection attempts per business per hour


class ConnectIn(BaseModel):
    name: str = Field("", max_length=60)
    url: str = Field(..., min_length=8, max_length=500)
    key: str = Field("", max_length=2000)


class UpdateIn(BaseModel):
    enabled: list[str] = Field(default_factory=list, max_length=50)
    active: bool | None = None


def _need_plan(cur: Current) -> None:
    if not plans.has(cur.org, "connections"):
        raise HTTPException(402, f"Connected tools are on the {plans.cheapest_with('connections')} plan and up.")


def _get(db: Session, cur: Current, server_id: int) -> ToolServer:
    s = db.get(ToolServer, server_id)
    if not s or s.org_id != cur.org.id:
        raise HTTPException(404, "Tool server not found.")
    return s


@router.get("")
def list_servers(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    servers = [tools.to_dict(s) for s in tools.list_for(db, cur.org)]
    return {"available": plans.has(cur.org, "connections"), "servers": servers}


@router.post("", status_code=201)
def connect(body: ConnectIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    _need_plan(cur)
    if not connect_limit.allow(f"org:{cur.org.id}"):
        raise HTTPException(429, "Too many tries. Wait a little and try again.")
    try:
        return tools.to_dict(tools.connect(db, cur.org, body.name, body.url, body.key))
    except tools.ToolError as e:
        raise HTTPException(400, str(e)) from e


@router.patch("/{server_id}")
def update(server_id: int, body: UpdateIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return tools.to_dict(tools.set_enabled(db, _get(db, cur, server_id), body.enabled, body.active))


@router.post("/{server_id}/refresh")
def refresh(server_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        return tools.to_dict(tools.refresh(db, _get(db, cur, server_id)))
    except tools.ToolError as e:
        raise HTTPException(400, str(e)) from e


@router.delete("/{server_id}", status_code=204)
def remove(server_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    db.delete(_get(db, cur, server_id))
    db.commit()
