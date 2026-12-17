"""Plans and billing: what the business is on, usage against its plan, choosing a plan, and Stripe's webhook."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.core import config
from app.db.session import get_db
from app.schemas import CheckoutIn
from app.services import billing, numbers, plans, usage, voice

router = APIRouter(tags=["billing"])
log = logging.getLogger(__name__)


@router.get("/api/plans")
def public_plans():
    """The plans, for the pricing page."""
    return {"trial_days": config.TRIAL_DAYS, "plans": plans.catalog()}


@router.get("/api/billing")
def get_billing(cur: Current = Depends(current), db: Session = Depends(get_db)):
    st = plans.state(cur.org)
    return st | {
        "usage": {
            "minutes": voice.minutes_this_month(db, cur.org),
            "minutes_limit": plans.phone_limit(cur.org),
            "seats": plans.seats_used(db, cur.org),
            "numbers": len(numbers.live(db, cur.org)),
        }
        | usage.summary(db, cur.org),
        "plans": plans.catalog(),
        "trial_days": config.TRIAL_DAYS,
        "can_manage": cur.user.role in ("owner", "admin"),
        "has_customer": bool(cur.org.stripe_customer_id),
    }


@router.post("/api/billing/checkout")
def start_checkout(body: CheckoutIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        return billing.checkout(db, cur.org, cur.user, body.plan, body.interval)
    except billing.BillingError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/api/billing/portal")
def open_portal(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        return billing.portal(db, cur.org)
    except billing.BillingError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/api/billing/webhook")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    """Stripe tells us about payments, plan changes and cancellations. Signed with STRIPE_WEBHOOK_SECRET."""
    payload = await request.body()
    try:
        event = billing.verify(payload, request.headers.get("stripe-signature", ""), config.STRIPE_WEBHOOK_SECRET)
    except (billing.BillingError, ValueError) as e:
        raise HTTPException(400, "Bad signature.") from e
    try:
        result = billing.handle(db, event)
    except billing.BillingError as e:  # Stripe retries failed deliveries
        log.warning("stripe event %s failed: %s", event.get("id"), e)
        raise HTTPException(502, "Couldn't process the event.") from e
    log.info("stripe %s %s: %s", event.get("type"), event.get("id"), result)
    return {"ok": True}
