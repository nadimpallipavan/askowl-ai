"""WhatsApp, Messenger and Instagram: Meta's webhook (public) and connecting accounts (admins)."""

import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.core import config
from app.db.session import get_db
from app.services import channels

router = APIRouter(prefix="/api/channels", tags=["messaging apps"])


@router.get("/meta")
def meta_verify(request: Request):
    """Meta checks the webhook address once, with the verify token typed into its settings."""
    q = request.query_params
    if (
        channels.enabled()
        and q.get("hub.mode") == "subscribe"
        and q.get("hub.verify_token") == config.META_VERIFY_TOKEN
    ):
        return Response(q.get("hub.challenge", ""), media_type="text/plain")
    raise HTTPException(403, "Verification failed.")


@router.post("/meta")
async def meta_webhook(request: Request):
    """Customer messages from WhatsApp, Messenger and Instagram. Answered in the background, so Meta
    gets its quick OK."""
    body = await request.body()
    if len(body) > 1_000_000 or not channels.signature_ok(body, request.headers.get("x-hub-signature-256", "")):
        raise HTTPException(403, "Bad signature.")
    try:
        payload = json.loads(body)
    except ValueError as e:
        raise HTTPException(400, "Not JSON.") from e
    return {"received": channels.receive(payload) if isinstance(payload, dict) else 0}


class ConnectIn(BaseModel):
    kind: str = Field(..., pattern=r"^(whatsapp|messenger|instagram)$")
    external_id: str = Field(..., min_length=3, max_length=40)
    token: str = Field(..., min_length=20, max_length=1000)


class ActiveIn(BaseModel):
    active: bool


@router.get("")
def list_channels(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return {
        "ready": channels.enabled(),  # the server's Meta app is set up
        "webhook_url": channels.webhook_url(),
        "connected": [channels.to_dict(x) for x in channels.list_for(db, cur.org)],
    }


@router.post("", status_code=201)
def connect(body: ConnectIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    if not channels.enabled():
        raise HTTPException(400, "Messaging apps aren't set up on this server yet.")
    try:
        return channels.to_dict(channels.connect(db, cur.org, body.kind, body.external_id, body.token))
    except channels.ChannelError as e:
        raise HTTPException(400, str(e)) from e


def _link(db: Session, cur: Current, link_id: int):
    try:
        return channels.get(db, cur.org, link_id)
    except LookupError as e:
        raise HTTPException(404, "Connection not found.") from e


@router.put("/{link_id}")
def set_active(link_id: int, body: ActiveIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    link = _link(db, cur, link_id)
    link.active = body.active
    db.commit()
    return channels.to_dict(link)


@router.delete("/{link_id}", status_code=204)
def disconnect(link_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    channels.disconnect(db, _link(db, cur, link_id))
