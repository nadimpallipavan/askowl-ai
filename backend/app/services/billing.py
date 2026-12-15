"""Billing with Stripe: checkout, plan changes, the billing portal, and keeping plans in sync.

Works in Stripe's test mode (sk_test_ keys, test cards) exactly as in live mode.

- Products and prices are created in Stripe automatically the first time they're needed, one price per
  plan and interval, found again later by their lookup key (askowl_growth_month, ...). Nothing to set up
  in the Stripe dashboard except the webhook.
- Choosing a plan opens Stripe Checkout. During a trial, the subscription starts with the days the trial
  has left, so nobody pays before their trial ends.
- Changing plan on an active subscription switches the price right away (prorated).
- "Manage billing" opens Stripe's own page for cards, invoices and cancelling.
- The webhook (signed with STRIPE_WEBHOOK_SECRET) keeps each business's plan, status and renewal date up to
  date: paid, changed, payment failed, cancelled.
"""

import hashlib
import hmac
import json
import logging
import time
from datetime import UTC, datetime
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Organization, User
from app.services import plans

log = logging.getLogger(__name__)
INTERVALS = {"month": "monthly", "year": "yearly"}
_price_ids: dict[str, str] = {}
_portal_config: dict[str, str] = {}


class BillingError(Exception):
    """Safe to show to the user."""


# ---------------------------------------------------------------- Stripe API
def _form(data: dict, prefix: str = "") -> list[tuple[str, str]]:
    """Stripe wants nested form fields: items[0][price]=..., metadata[org_id]=..."""
    out: list[tuple[str, str]] = []
    for key, value in data.items():
        name = f"{prefix}[{key}]" if prefix else str(key)
        if isinstance(value, dict):
            out += _form(value, name)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                if isinstance(item, dict):
                    out += _form(item, f"{name}[{i}]")
                else:
                    out.append((f"{name}[{i}]", str(item)))
        elif isinstance(value, bool):
            out.append((name, "true" if value else "false"))
        elif value is not None:
            out.append((name, str(value)))
    return out


def stripe(method: str, path: str, data: dict | None = None, params: dict | None = None) -> dict:
    """One call to Stripe's API. Raises BillingError with a plain message when it fails."""
    if not config.STRIPE_SECRET_KEY:
        raise BillingError("Billing isn't set up on this server yet.")
    try:
        r = httpx.request(
            method,
            f"{config.STRIPE_API}/v1/{path}",
            content=urlencode(_form(data)) if data else None,
            params=_form(params) if params else None,
            headers={"Content-Type": "application/x-www-form-urlencoded"} if data else None,
            auth=(config.STRIPE_SECRET_KEY, ""),
            timeout=20,
        )
    except httpx.HTTPError as e:
        log.warning("stripe %s %s: %s", method, path, e)
        raise BillingError("Couldn't reach the payment service. Please try again.") from e
    body = r.json() if r.content else {}
    if r.status_code >= 400:
        msg = (body.get("error") or {}).get("message", "")
        log.warning("stripe %s %s -> %s %s", method, path, r.status_code, msg)
        raise BillingError("The payment service said: " + (msg or "something went wrong."))
    return body


# ---------------------------------------------------------------- prices
def lookup_key(plan: str, interval: str) -> str:
    return f"askowl_{plan}_{interval}"


def price_id(plan: str, interval: str) -> str:
    """The Stripe price for a plan, created the first time it's needed."""
    key = lookup_key(plan, interval)
    if key in _price_ids:
        return _price_ids[key]
    found = stripe("GET", "prices", params={"lookup_keys": [key], "active": True, "limit": 1})["data"]
    if found:
        _price_ids[key] = found[0]["id"]
        return found[0]["id"]
    p = plans.PLANS[plan]
    products = stripe("GET", "products/search", params={"query": f"metadata['askowl_plan']:'{plan}'"})["data"]
    product = (
        products[0]["id"]
        if products
        else stripe(
            "POST",
            "products",
            {"name": f"AskOwl {p['name']}", "description": p["blurb"], "metadata": {"askowl_plan": plan}},
        )["id"]
    )
    price = stripe(
        "POST",
        "prices",
        {
            "product": product,
            "currency": "usd",
            "unit_amount": p[INTERVALS[interval]] * 100,
            "recurring": {"interval": interval},
            "lookup_key": key,
            "nickname": f"{p['name']} ({'yearly' if interval == 'year' else 'monthly'})",
            "metadata": {"askowl_plan": plan, "interval": interval},
        },
    )
    _price_ids[key] = price["id"]
    return price["id"]


def _plan_of(price: dict) -> tuple[str, str]:
    """Which AskOwl plan and interval a Stripe price is."""
    plan = (price.get("metadata") or {}).get("askowl_plan", "")
    if not plan:
        parts = (price.get("lookup_key") or "").split("_")  # askowl_growth_month
        plan = parts[1] if len(parts) == 3 and parts[0] == "askowl" else ""
    interval = (price.get("recurring") or {}).get("interval", "month")
    return (plan if plan in plans.PLANS else ""), interval


# ---------------------------------------------------------------- customers and checkout
def _customer(db: Session, org: Organization, user: User) -> str:
    if org.stripe_customer_id:
        return org.stripe_customer_id
    c = stripe(
        "POST",
        "customers",
        {"email": user.email, "name": org.name, "metadata": {"org_id": org.id, "slug": org.slug}},
    )
    org.stripe_customer_id = c["id"]
    db.commit()
    return c["id"]


def checkout(db: Session, org: Organization, user: User, plan: str, interval: str) -> dict:
    """Start paying for a plan. Returns {"url"} to open (Stripe Checkout), or {"changed": True}."""
    if plan not in plans.PLANS or interval not in INTERVALS:
        raise BillingError("Choose Starter, Growth or Pro, monthly or yearly.")
    price = price_id(plan, interval)
    if org.stripe_subscription_id and org.subscription_status in ("active", "past_due"):
        return change_plan(db, org, price)
    app = config.app_url("billing")
    data: dict = {
        "mode": "subscription",
        "customer": _customer(db, org, user),
        "client_reference_id": str(org.id),
        "line_items": [{"price": price, "quantity": 1}],
        "success_url": app + ("&" if "?" in app else "?") + "checkout=done",
        "cancel_url": app,
        "allow_promotion_codes": True,
        "billing_address_collection": "auto",
        "subscription_data": {"metadata": {"org_id": org.id, "plan": plan}},
        "metadata": {"org_id": org.id, "plan": plan},
    }
    trial_end = org.trial_ends_at
    if org.plan == "trial" and trial_end:
        trial_end = trial_end if trial_end.tzinfo else trial_end.replace(tzinfo=UTC)
        if (trial_end - datetime.now(UTC)).total_seconds() > 48 * 3600:  # Stripe needs 2+ days ahead
            data["subscription_data"]["trial_end"] = int(trial_end.timestamp())
    session = stripe("POST", "checkout/sessions", data)
    return {"url": session["url"]}


def change_plan(db: Session, org: Organization, price: str) -> dict:
    sub = stripe("GET", f"subscriptions/{org.stripe_subscription_id}")
    item = sub["items"]["data"][0]["id"]
    sub = stripe(
        "POST",
        f"subscriptions/{org.stripe_subscription_id}",
        {
            "items": [{"id": item, "price": price}],
            "proration_behavior": "create_prorations",
            "cancel_at_period_end": False,
        },
    )
    apply_subscription(db, org, sub)
    return {"changed": True, "plan": org.plan}


def portal(db: Session, org: Organization) -> dict:
    """Stripe's page for cards, invoices and cancelling."""
    if not org.stripe_customer_id:
        raise BillingError("Choose a plan first.")
    data = {"customer": org.stripe_customer_id, "return_url": config.app_url("billing")}
    try:
        return {"url": stripe("POST", "billing_portal/sessions", data)["url"]}
    except BillingError:
        # Test mode has no portal settings until someone saves them; create simple ones once.
        if "config" not in _portal_config:
            cfg = stripe(
                "POST",
                "billing_portal/configurations",
                {
                    "business_profile": {"headline": "AskOwl billing"},
                    "features": {
                        "invoice_history": {"enabled": True},
                        "payment_method_update": {"enabled": True},
                        "customer_update": {"enabled": True, "allowed_updates": ["email", "address", "name"]},
                        "subscription_cancel": {"enabled": True, "mode": "at_period_end"},
                    },
                },
            )
            _portal_config["config"] = cfg["id"]
        return {
            "url": stripe("POST", "billing_portal/sessions", data | {"configuration": _portal_config["config"]})["url"]
        }


# ---------------------------------------------------------------- keeping plans in sync
def apply_subscription(db: Session, org: Organization, sub: dict) -> None:
    """Copy a Stripe subscription onto the business."""
    items = (sub.get("items") or {}).get("data") or []
    plan, interval = _plan_of(items[0]["price"]) if items else ("", "month")
    status = sub.get("status", "")
    if plan:
        org.plan = plan
    org.billing_interval = interval
    org.stripe_subscription_id = sub.get("id", org.stripe_subscription_id)
    if sub.get("customer") and isinstance(sub["customer"], str):
        org.stripe_customer_id = sub["customer"]
    org.subscription_status = {
        "active": "active",
        "trialing": "active",  # paid plan chosen during the free trial: plan applies now, billing at trial end
        "past_due": "past_due",
        "unpaid": "past_due",
        "canceled": "canceled",
        "incomplete_expired": "canceled",
    }.get(status, "")
    end = sub.get("current_period_end") or (items[0].get("current_period_end") if items else None)
    if sub.get("cancel_at_period_end") and status in ("active", "trialing"):
        org.subscription_status = "active"  # still paid until the end; cancel_at shows on the page
    org.current_period_end = datetime.fromtimestamp(end, UTC) if end else None
    db.commit()


def _org_for(db: Session, obj: dict) -> Organization | None:
    meta = obj.get("metadata") or {}
    if meta.get("org_id"):
        org = db.get(Organization, int(meta["org_id"]))
        if org:
            return org
    ref = obj.get("client_reference_id")
    if ref and str(ref).isdigit():
        org = db.get(Organization, int(ref))
        if org:
            return org
    customer = obj.get("customer")
    if customer:
        return db.scalar(select(Organization).where(Organization.stripe_customer_id == customer))
    return None


def verify(payload: bytes, header: str, secret: str, tolerance: int = 300) -> dict:
    """Check Stripe's signature (Stripe-Signature: t=...,v1=...) and return the event."""
    parts = dict(p.split("=", 1) for p in (header or "").split(",") if "=" in p)
    sigs = [v for k, v in (p.split("=", 1) for p in (header or "").split(",") if "=" in p) if k == "v1"]
    try:
        stamp = int(parts.get("t", "0"))
    except ValueError:
        stamp = 0
    if not secret or not stamp or not sigs or abs(time.time() - stamp) > tolerance:
        raise BillingError("Bad signature.")
    expected = hmac.new(secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in sigs):
        raise BillingError("Bad signature.")
    return json.loads(payload)


def handle(db: Session, event: dict) -> str:
    """One webhook event. Returns what happened (for the log)."""
    kind = event.get("type", "")
    obj = (event.get("data") or {}).get("object") or {}
    if kind == "checkout.session.completed" and obj.get("subscription"):
        org = _org_for(db, obj)
        if not org:
            return "no business"
        if obj.get("customer"):
            org.stripe_customer_id = obj["customer"]
        apply_subscription(db, org, stripe("GET", f"subscriptions/{obj['subscription']}"))
        return f"org {org.id}: {org.plan} {org.subscription_status}"
    if kind.startswith("customer.subscription."):
        org = _org_for(db, obj)
        if not org:
            return "no business"
        if org.stripe_subscription_id and obj.get("id") != org.stripe_subscription_id and kind.endswith("deleted"):
            return "old subscription"
        apply_subscription(db, org, obj)
        return f"org {org.id}: {org.plan} {org.subscription_status}"
    if kind == "invoice.payment_failed":
        org = _org_for(db, obj)
        if org and org.subscription_status == "active":
            org.subscription_status = "past_due"
            db.commit()
        return "payment failed"
    return "ignored"
