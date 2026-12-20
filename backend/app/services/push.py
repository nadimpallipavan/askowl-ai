"""Push notifications to the AskOwl phone app (and desktop browsers), using the Web Push standard.

Each phone or browser that turns notifications on gives us a subscription: an address at its push
service (Apple, Google, Mozilla or Microsoft) and keys to encrypt messages for it. We sign each message
with our own key (VAPID), made automatically the first time and kept in the database, so nothing needs
setting up. Messages are encrypted end to end; the push service can't read them.

Who gets what:
- a customer needs a person (website or phone): team members who have "Email me when ..." turned on;
- a message in a live chat someone joined: only that person;
- a new booking: everyone on the team with notifications on.
"""

import base64
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from cryptography.hazmat.primitives import serialization
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import config
from app.core.ratelimit import Limiter
from app.db import session
from app.db.models import PushSubscription, ServerKey, User

log = logging.getLogger(__name__)

# Only real push services: stops anyone from making our server send requests to other addresses.
PUSH_HOSTS = (".googleapis.com", ".mozilla.com", ".push.apple.com", ".notify.windows.com")
MAX_PER_USER = 10
INLINE = False  # tests: send in the calling thread

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="askowl-push")
per_org = Limiter(300, 60 * 60)
_key_cache: dict[str, str] = {}


class PushError(Exception):
    """The message is safe to show."""


# ---------------- Our signing key ----------------
def _private_pem(db: Session) -> str:
    if "pem" in _key_cache:
        return _key_cache["pem"]
    row = db.get(ServerKey, "vapid_private")
    if not row:
        from py_vapid import Vapid02

        v = Vapid02()
        v.generate_keys()
        db.add(ServerKey(name="vapid_private", value=v.private_pem().decode()))
        try:
            db.commit()
        except IntegrityError:  # another server process made it at the same moment: use theirs
            db.rollback()
        row = db.get(ServerKey, "vapid_private")
    _key_cache["pem"] = row.value
    return row.value


def public_key(db: Session) -> str:
    """The key browsers need to subscribe (base64url, uncompressed P-256 point)."""
    from py_vapid import Vapid02

    v = Vapid02.from_pem(_private_pem(db).encode())
    raw = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


# ---------------- Subscriptions ----------------
def check_endpoint(endpoint: str) -> str:
    p = urlparse(endpoint or "")
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not any(host.endswith(h) or host == h.lstrip(".") for h in PUSH_HOSTS):
        raise PushError("This browser's push service isn't supported.")
    return endpoint


def subscribe(db: Session, user: User, endpoint: str, p256dh: str, auth: str, label: str = "") -> PushSubscription:
    endpoint = check_endpoint(endpoint)
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
    if sub is None:
        count = len(db.scalars(select(PushSubscription.id).where(PushSubscription.user_id == user.id)).all())
        if count >= MAX_PER_USER:
            raise PushError(f"You can get notifications on up to {MAX_PER_USER} devices. Remove one first.")
        sub = PushSubscription(endpoint=endpoint)
        db.add(sub)
    # The same browser re-subscribing (or a new person logging in on it) takes the subscription over.
    sub.user_id, sub.org_id = user.id, user.org_id
    sub.p256dh, sub.auth, sub.label = p256dh[:200], auth[:100], " ".join(label.split())[:120]
    db.commit()
    return sub


def unsubscribe(db: Session, user: User, endpoint: str = "", sub_id: int | None = None) -> bool:
    q = select(PushSubscription).where(PushSubscription.user_id == user.id)
    q = q.where(PushSubscription.id == sub_id) if sub_id else q.where(PushSubscription.endpoint == endpoint)
    sub = db.scalar(q)
    if not sub:
        return False
    db.delete(sub)
    db.commit()
    return True


def devices(db: Session, user: User) -> list[dict]:
    rows = db.scalars(select(PushSubscription).where(PushSubscription.user_id == user.id).order_by(PushSubscription.id))
    return [{"id": s.id, "label": s.label or "Device", "created_at": s.created_at.isoformat()} for s in rows]


# ---------------- Sending ----------------
def _send(sub: dict, data: str, pem: str) -> int:
    """One push. Returns the HTTP status (0 if it couldn't connect)."""
    from py_vapid import Vapid02
    from pywebpush import WebPushException, webpush

    # Push services want a way to reach whoever sends the pushes: our contact email, else our web address.
    site = config.app_url("").rstrip("/")
    if config.CONTACT_EMAIL:
        claims = {"sub": f"mailto:{config.CONTACT_EMAIL}"}
    else:
        claims = {"sub": site if site.startswith("https://") else "mailto:push@askowl.invalid"}
    try:
        r = webpush(
            subscription_info={"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
            data=data,
            vapid_private_key=Vapid02.from_pem(pem.encode()),
            vapid_claims=claims,
            ttl=3600,
            timeout=10,
        )
        return r.status_code
    except WebPushException as e:
        return e.response.status_code if e.response is not None else 0
    except Exception:  # noqa: BLE001 - network trouble: skip this one
        log.exception("push failed")
        return 0


def _deliver(subs: list[dict], data: str) -> None:
    with session.SessionLocal() as db:
        pem = _private_pem(db)
        gone = []
        for s in subs:
            status = _send(s, data, pem)
            if status in (404, 410):  # the phone unsubscribed or the app was removed
                gone.append(s["id"])
        if gone:
            for sub in db.scalars(select(PushSubscription).where(PushSubscription.id.in_(gone))):
                db.delete(sub)
            db.commit()


def notify(db: Session, org_id: int, user_ids: list[int] | None, title: str, body: str, view: str, tag: str) -> int:
    """Queue a notification for these team members (None = everyone in the business). Never raises."""
    try:
        q = select(PushSubscription).where(PushSubscription.org_id == org_id)
        if user_ids is not None:
            if not user_ids:
                return 0
            q = q.where(PushSubscription.user_id.in_(user_ids))
        subs = [{"id": s.id, "endpoint": s.endpoint, "p256dh": s.p256dh, "auth": s.auth} for s in db.scalars(q)]
        if not subs or not per_org.allow(str(org_id)):
            return 0
        data = json.dumps(
            {"title": title[:120], "body": " ".join(body.split())[:240], "url": f"/app/#{view}", "tag": tag}
        )
        if INLINE:
            _deliver(subs, data)
        else:
            _pool.submit(_deliver, subs, data)
        return len(subs)
    except Exception:  # noqa: BLE001 - notifications must never break answering customers
        log.exception("push notify failed")
        return 0


def handoff(db: Session, ticket) -> None:
    who = ticket.contact_name or ("A caller" if ticket.channel == "voice" else "A website visitor")
    if ticket.assigned_to_id:  # routed to someone: only they get the notification
        notify(
            db,
            ticket.org_id,
            [ticket.assigned_to_id],
            f"{who} is yours",
            ticket.question,
            "inbox",
            f"ticket-{ticket.id}",
        )
        return
    ids = [u.id for u in db.scalars(select(User).where(User.org_id == ticket.org_id, User.notify_handoffs.is_(True)))]
    notify(db, ticket.org_id, ids, f"{who} needs a person", ticket.question, "inbox", f"ticket-{ticket.id}")


def chat_message(db: Session, chat, text: str) -> None:
    if chat.status == "human" and chat.agent_id:
        who = chat.visitor_name or "Your website visitor"
        notify(db, chat.org_id, [chat.agent_id], f"New message from {who}", text, "inbox", f"chat-{chat.id}")


def booking(db: Session, appt, when: str) -> None:
    body = f"{appt.service_name} for {appt.customer_name}, {when}"
    notify(db, appt.org_id, None, "New booking", body, "appointments", f"booking-{appt.id}")
