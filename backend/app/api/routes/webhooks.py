"""Webhooks (admins): send handoffs and bookings to Zapier, Make, Slack, Discord or any system."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Current, admin
from app.core import config
from app.db.models import Webhook
from app.db.session import get_db
from app.schemas import WebhookIn, WebhookUpdate
from app.services import plans, webhooks

router = APIRouter(tags=["webhooks"], dependencies=[Depends(plans.require("connections"))])


def _hook(db: Session, cur: Current, hook_id: int) -> Webhook:
    try:
        return webhooks.get(db, cur.org, hook_id)
    except LookupError as e:
        raise HTTPException(404, "Not found.") from e


@router.get("/api/webhooks")
def list_webhooks(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Webhook).where(Webhook.org_id == cur.org.id).order_by(Webhook.id)).all()
    return {
        "webhooks": [webhooks.to_dict(db, h) for h in rows],
        "events": [{"name": k, "description": v} for k, v in webhooks.EVENTS.items()],
        "limit": config.WEBHOOKS_PER_BUSINESS,
    }


@router.post("/api/webhooks", status_code=201)
def add_webhook(body: WebhookIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        hook = webhooks.create(db, cur.org, body.url, body.events, body.description)
    except webhooks.WebhookError as e:
        raise HTTPException(400, str(e)) from e
    return webhooks.to_dict(db, hook)


@router.patch("/api/webhooks/{hook_id}")
def change_webhook(hook_id: int, body: WebhookUpdate, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    hook = _hook(db, cur, hook_id)
    try:
        webhooks.update(db, hook, body.url, body.events, body.description, body.active)
    except webhooks.WebhookError as e:
        raise HTTPException(400, str(e)) from e
    return webhooks.to_dict(db, hook)


@router.post("/api/webhooks/{hook_id}/secret")
def renew_secret(hook_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return webhooks.to_dict(db, webhooks.new_secret(db, _hook(db, cur, hook_id)))


@router.post("/api/webhooks/{hook_id}/test")
def test_webhook(hook_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return webhooks.send_test(db, cur.org, _hook(db, cur, hook_id))


@router.get("/api/webhooks/{hook_id}/deliveries")
def list_deliveries(hook_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return webhooks.deliveries(db, _hook(db, cur, hook_id))


@router.delete("/api/webhooks/{hook_id}", status_code=204)
def remove_webhook(hook_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    db.delete(_hook(db, cur, hook_id))
    db.commit()
