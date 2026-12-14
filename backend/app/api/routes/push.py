"""Push notifications for the phone app: each team member turns them on per device."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.session import get_db
from app.schemas import PushSubscribeIn, PushUnsubscribeIn
from app.services import push

router = APIRouter(prefix="/api/push", tags=["push notifications"])


@router.get("/key")
def key(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return {"public_key": push.public_key(db)}


@router.get("/devices")
def devices(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return push.devices(db, cur.user)


@router.post("/subscribe", status_code=201)
def subscribe(body: PushSubscribeIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    try:
        sub = push.subscribe(db, cur.user, body.endpoint, body.keys.p256dh, body.keys.auth, body.label)
    except push.PushError as e:
        raise HTTPException(400, str(e)) from e
    return {"id": sub.id}


@router.post("/unsubscribe")
def unsubscribe(body: PushUnsubscribeIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return {"removed": push.unsubscribe(db, cur.user, body.endpoint, body.id)}


@router.post("/test")
def test(cur: Current = Depends(current), db: Session = Depends(get_db)):
    sent = push.notify(
        db,
        cur.org.id,
        [cur.user.id],
        "AskOwl notifications are on",
        "You'll get alerts like this one.",
        "overview",
        "test",
    )
    if not sent:
        raise HTTPException(400, "Turn on notifications on this device first.")
    return {"sent": sent}
