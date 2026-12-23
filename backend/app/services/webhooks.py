"""Webhooks: send handoffs and bookings to other tools the moment they happen.

A business adds an address (a Zapier or Make "catch hook", a Slack or Discord incoming webhook, or
its own system) and picks events. AskOwl POSTs JSON to it in the background:

    {"id": "evt_...", "event": "handoff.created", "created_at": "...", "summary": "...",
     "business": {"id", "name", "slug"}, "data": {...}}

Slack (hooks.slack.com) and Discord (discord.com/api/webhooks) addresses get a plain message in
the format those services expect instead.

Every request is signed so the receiver can check it came from AskOwl:
    X-AskOwl-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "<t>.<raw body>" with the webhook secret>

Safety: https only, public internet addresses only (checked when saved and before each send),
redirects not followed, 10-second timeout, responses not stored. Failed sends are retried twice
(after 5 s and 30 s); after WEBHOOK_DISABLE_AFTER failures in a row the webhook is paused.
Retries waiting in memory are lost if the server restarts (at-most-once after a restart).
"""

import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import config
from app.core.ratelimit import Limiter
from app.db import session
from app.db.models import Organization, Webhook, WebhookDelivery

log = logging.getLogger(__name__)

EVENTS = {
    "handoff.created": "A customer's question was handed to your team (website chat or phone)",
    "handoff.updated": "A handoff changed: contact details left, assigned, closed or reopened",
    "appointment.booked": "An appointment was booked (website chat or by your team)",
    "appointment.cancelled": "An appointment was cancelled",
    "appointment.rescheduled": "A customer moved their appointment to another time",
    "call.ended": "A phone call ended (with its summary and full transcript)",
    "conversation.message": "Your team replied in a conversation started through the API (so your app can show it)",
}
KEEP_DELIVERIES = 50
RETRY_DELAYS = (0, 5, 30)  # seconds before each attempt
INLINE = False  # tests: send in the calling thread instead of the background pool

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="askowl-webhooks")
events_per_org = Limiter(config.WEBHOOK_EVENTS_PER_HOUR, 60 * 60)


class WebhookError(Exception):
    """A rule was broken; the message is safe to show."""


# ---------------- Addresses ----------------
def style(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host == "hooks.slack.com":
        return "slack"
    if host in ("discord.com", "discordapp.com") and urlparse(url).path.startswith("/api/webhooks/"):
        return "discord"
    return "json"


def check_url(url: str) -> str:
    """Return the cleaned address, or raise WebhookError saying what's wrong."""
    url = (url or "").strip()
    parts = urlparse(url)
    allowed = ("https", "http") if config.WEBHOOK_ALLOW_PRIVATE else ("https",)
    if parts.scheme not in allowed or not parts.hostname:
        raise WebhookError("Enter an address starting with https://")
    if len(url) > 500:
        raise WebhookError("That address is too long (500 characters at most).")
    if config.WEBHOOK_ALLOW_PRIVATE:
        return url
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443)
    except (socket.gaierror, UnicodeError) as e:
        raise WebhookError("That address could not be found. Check it for typos.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise WebhookError("Addresses on private or internal networks are not allowed.")
    return url


# ---------------- Managing webhooks ----------------
def _events(names: list[str]) -> str:
    chosen = [n for n in EVENTS if n in set(names)]
    if not chosen:
        raise WebhookError("Pick at least one event to send.")
    return ",".join(chosen)


def create(db: Session, org: Organization, url: str, events: list[str], description: str = "") -> Webhook:
    count = len(db.scalars(select(Webhook.id).where(Webhook.org_id == org.id)).all())
    if count >= config.WEBHOOKS_PER_BUSINESS:
        raise WebhookError(f"You can have up to {config.WEBHOOKS_PER_BUSINESS} webhooks. Remove one first.")
    hook = Webhook(
        org_id=org.id,
        url=check_url(url),
        events=_events(events),
        description=" ".join(description.split())[:100],
        secret="whsec_" + secrets.token_urlsafe(24),
    )
    db.add(hook)
    db.commit()
    db.refresh(hook)
    return hook


def get(db: Session, org: Organization, hook_id: int) -> Webhook:
    hook = db.get(Webhook, hook_id)
    if not hook or hook.org_id != org.id:
        raise LookupError
    return hook


def update(db: Session, hook: Webhook, url=None, events=None, description=None, active=None) -> Webhook:
    if url is not None and url.strip() != hook.url:
        hook.url = check_url(url)
    if events is not None:
        hook.events = _events(events)
    if description is not None:
        hook.description = " ".join(description.split())[:100]
    if active is not None:
        hook.active = active
        if active:  # turning back on clears the pause
            hook.fail_streak, hook.disabled_reason = 0, ""
    db.commit()
    return hook


def new_secret(db: Session, hook: Webhook) -> Webhook:
    hook.secret = "whsec_" + secrets.token_urlsafe(24)
    db.commit()
    return hook


def to_dict(db: Session, hook: Webhook) -> dict:
    q = select(WebhookDelivery).where(WebhookDelivery.webhook_id == hook.id)
    last = db.scalars(q.order_by(WebhookDelivery.id.desc()).limit(1)).first()
    return {
        "id": hook.id,
        "url": hook.url,
        "style": style(hook.url),
        "description": hook.description,
        "events": [e for e in hook.events.split(",") if e],
        "secret": hook.secret,
        "active": hook.active,
        "disabled_reason": hook.disabled_reason,
        "created_at": hook.created_at.isoformat(),
        "last": delivery_dict(last) if last else None,
    }


def delivery_dict(d: WebhookDelivery) -> dict:
    return {
        "id": d.delivery_id,
        "event": d.event,
        "ok": d.ok,
        "status_code": d.status_code,
        "error": d.error,
        "attempts": d.attempts,
        "duration_ms": d.duration_ms,
        "at": d.created_at.isoformat(),
    }


def deliveries(db: Session, hook: Webhook) -> list[dict]:
    rows = db.scalars(
        select(WebhookDelivery)
        .where(WebhookDelivery.webhook_id == hook.id)
        .order_by(WebhookDelivery.id.desc())
        .limit(KEEP_DELIVERIES)
    )
    return [delivery_dict(d) for d in rows]


# ---------------- Messages ----------------
def summary(event: str, data: dict) -> str:
    if event.startswith("handoff"):
        who = data.get("contact_name") or data.get("caller") or "A customer"
        contact = f" ({data['contact']})" if data.get("contact") else ""
        q = " ".join(str(data.get("question", "")).split())[:300]
        head = {
            "created": "needs a person",
            "contact": "left contact details",
            "assigned": f"was assigned to {data.get('assigned_to') or 'nobody'}",
            "closed": "was closed",
            "reopened": "was reopened",
            "test": "needs a person (test)",
        }.get(data.get("change", "created"), "was updated")
        return f"Ticket #{data.get('id')}: {who}{contact} {head}. Question: “{q}”"
    if event.startswith("appointment"):
        did = {"appointment.booked": "booked", "appointment.rescheduled": "moved"}.get(event, "cancelled")
        contact = f" ({data['customer_contact']})" if data.get("customer_contact") else ""
        who = f"{data.get('customer_name')}{contact}"
        return f"Appointment {did}: {data.get('service')} for {who}, {data.get('when_local')}"
    if event == "call.ended":
        who = data.get("caller") or "A caller"
        how = f"{data.get('length') or 'ended'}, {data.get('outcome_label', '').lower()}"
        return f"Call from {who} ({how}): {data.get('summary', '')}"
    if event == "conversation.message":
        who = data.get("name") or "Your team"
        return f"{who} replied in conversation #{data.get('conversation_id')}: {data.get('text', '')}"
    return "Test message from AskOwl: your webhook works."


def payload(org: Organization, event: str, data: dict) -> dict:
    return {
        "id": "evt_" + secrets.token_hex(12),
        "event": event,
        "created_at": datetime.now(UTC).isoformat(),
        "summary": summary(event, data),
        "business": {"id": org.id, "name": org.name, "slug": org.slug},
        "data": data,
    }


def body_for(url: str, p: dict) -> bytes:
    kind = style(url)
    link = p["data"].get("link", "")
    text = p["summary"] + (f"\n{link}" if link else "")
    if kind == "slack":
        doc = {"text": f"*{p['business']['name']}* · {text}"}
    elif kind == "discord":
        doc = {"content": f"**{p['business']['name']}** · {text}"[:2000]}
    else:
        doc = p
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()


def sign(secret: str, body: bytes, ts: int | None = None) -> str:
    ts = int(time.time()) if ts is None else ts
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def verify(secret: str, body: bytes, header: str, tolerance: int = 300) -> bool:
    """How a receiver checks a request (also used by the tests)."""
    try:
        parts = dict(x.split("=", 1) for x in header.split(","))
        ts = int(parts["t"])
    except (ValueError, KeyError):
        return False
    if abs(time.time() - ts) > tolerance:
        return False
    return hmac.compare_digest(sign(secret, body, ts), header)


# ---------------- Sending ----------------
def _attempt(url: str, secret: str, event: str, delivery_id: str, body: bytes) -> tuple[bool, int, str, bool]:
    """One POST. Returns (ok, status_code, error, worth_retrying)."""
    try:
        check_url(url)
    except WebhookError as e:
        return False, 0, str(e), False
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "AskOwl-Webhooks/1.0",
        "X-AskOwl-Event": event,
        "X-AskOwl-Delivery": delivery_id,
        "X-AskOwl-Signature": sign(secret, body),
    }
    try:
        with httpx.Client(timeout=config.WEBHOOK_TIMEOUT_SECONDS, follow_redirects=False) as client:
            r = client.post(url, content=body, headers=headers)
    except httpx.TimeoutException:
        return False, 0, "No answer within the time limit.", True
    except httpx.HTTPError:
        return False, 0, "Couldn't connect to that address.", True
    if 200 <= r.status_code < 300:
        return True, r.status_code, "", False
    if 300 <= r.status_code < 400:
        return False, r.status_code, "The address redirects somewhere else; use the final address.", False
    retry = r.status_code >= 500 or r.status_code in (408, 429)
    return False, r.status_code, f"The address answered with error {r.status_code}.", retry


def _record(db: Session, hook: Webhook, delivery_id: str, event: str, result: tuple, attempts: int, ms: int) -> dict:
    ok, code, error, _ = result
    d = WebhookDelivery(
        webhook_id=hook.id,
        org_id=hook.org_id,
        delivery_id=delivery_id,
        event=event,
        ok=ok,
        status_code=code,
        error=error[:300],
        attempts=attempts,
        duration_ms=ms,
    )
    db.add(d)
    if ok:
        hook.fail_streak = 0
    elif event != "test":
        hook.fail_streak += 1
        if hook.fail_streak >= config.WEBHOOK_DISABLE_AFTER and hook.active:
            hook.active = False
            hook.disabled_reason = f"Paused after {hook.fail_streak} failed sends in a row. Last problem: {error}"[:300]
    db.flush()
    old = db.scalars(
        select(WebhookDelivery.id)
        .where(WebhookDelivery.webhook_id == hook.id)
        .order_by(WebhookDelivery.id.desc())
        .offset(KEEP_DELIVERIES)
    ).all()
    if old:
        db.execute(delete(WebhookDelivery).where(WebhookDelivery.id.in_(old)))
    db.commit()
    return delivery_dict(d)


def deliver(hook_id: int, p: dict) -> None:
    """Send one event to one webhook with retries (runs in the background pool)."""
    attempts, result, started = 0, (False, 0, "Not sent.", False), time.monotonic()
    try:
        with session.SessionLocal() as db:
            hook = db.get(Webhook, hook_id)
            if not hook or not hook.active:
                return
            url, secret = hook.url, hook.secret
        body = body_for(url, p)
        for delay in RETRY_DELAYS:
            if delay:
                time.sleep(delay)
            attempts += 1
            result = _attempt(url, secret, p["event"], p["id"], body)
            if result[0] or not result[3]:
                break
        with session.SessionLocal() as db:
            hook = db.get(Webhook, hook_id)
            if hook:
                _record(db, hook, p["id"], p["event"], result, attempts, int((time.monotonic() - started) * 1000))
    except Exception:  # noqa: BLE001 - a webhook must never break anything else
        log.exception("webhook %s: sending failed", hook_id)


def emit(db: Session, org_id: int, event: str, data: dict) -> int:
    """Queue an event for every active webhook of this business that wants it. Never raises.
    Returns how many sends were queued."""
    try:
        hooks = db.scalars(select(Webhook).where(Webhook.org_id == org_id, Webhook.active.is_(True))).all()
        hooks = [h for h in hooks if event in h.events.split(",")]
        if not hooks or not events_per_org.allow(str(org_id)):
            return 0
        org = db.get(Organization, org_id)
        p = payload(org, event, data)
        for h in hooks:
            if INLINE:
                deliver(h.id, p)
            else:
                _pool.submit(deliver, h.id, p)
        return len(hooks)
    except Exception:  # noqa: BLE001
        log.exception("webhook event %s for business %s could not be queued", event, org_id)
        return 0


def send_test(db: Session, org: Organization, hook: Webhook) -> dict:
    """Send a sample handoff now (one attempt) and report what happened."""
    sample = {
        "id": 0,
        "change": "test",
        "channel": "web",
        "question": "This is a test from AskOwl. Do you open on Sundays?",
        "contact_name": "Test Customer",
        "contact": "test@example.com",
        "status": "handoff",
        "link": config.app_url("tickets"),
    }
    p = payload(org, "test", sample)
    p["summary"] = "Test message from AskOwl: your webhook works. " + summary("handoff.created", sample)
    started = time.monotonic()
    result = _attempt(hook.url, hook.secret, "test", p["id"], body_for(hook.url, p))
    return _record(db, hook, p["id"], "test", result, 1, int((time.monotonic() - started) * 1000))


# ---------------- Event data ----------------
def ticket_data(db: Session, t, change: str, by: str = "") -> dict:
    from app.services import tickets

    d = tickets.to_dict(t, db)
    d.pop("sources", None)
    d["assigned_to"] = (d.get("assigned_to") or {}).get("name", "")
    return d | {"change": change, "by": by, "link": config.app_url("tickets")}


def appointment_data(a, org: Organization) -> dict:
    from app.services import booking

    tz = booking.zone(org)
    return booking.appointment_dict(a, tz) | {
        "timezone": str(tz),
        "when_local": booking.when_text(a, org),
        "link": config.app_url("appointments"),
    }
